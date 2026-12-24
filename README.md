# social-mcp

面向海内外社媒的 MCP 服务。当前提供**小红书**、**X（Twitter）**与**脉脉**的登录接入、基于登录态的帖子搜索与结构化 Markdown 导出，以及 **X 的草稿式发帖 UI 自动化**：复用本机已安装的 Chrome / Edge / Chromium，在独立 profile 中持久化登录态。

> 搜索使用 UI 自动化读取帖子卡片，不依赖平台私有 API；发帖只支持 X，默认 dry run 只填入编辑器，用户明确授权后才真正点击发布；小红书与脉脉发帖尚未适配。

## 工具

| 工具 | 作用 |
| --- | --- |
| `list_platforms` | 列出已接入平台、登录地址与专用 profile 目录 |
| `open_login(platform)` | 唯一使用有窗口模式的工具：打开本机浏览器并进入平台登录页，由用户自行扫码或输入账号密码 |
| `check_login(platform)` | 使用无头浏览器检查指定平台是否已登录，只返回布尔状态，不输出 cookie 值 |
| `prepare_post(platform, text, media_paths, dry_run)` | 使用无头浏览器打开 X 发帖编辑器并填入文字与媒体；默认 `dry_run=true` 不发布，仅在用户明确授权时传 `dry_run=false` 真正发布 |
| `search_posts(platform, query, limit, output_path)` | 使用无头浏览器基于登录态搜索 X、小红书或脉脉帖子，以帖子为粒度返回结构化结果并保存为 Markdown |
| `browser_status` | 查看后台浏览器、可执行文件、profile 与运行模式，不启动浏览器 |
| `close_browser` | 关闭后台浏览器，登录态保留在 profile 中 |

平台 ID：

- `xiaohongshu`：别名 `xhs`、`小红书`
- `x`：别名 `twitter`
- `maimai`：别名 `脉脉`

## 登录流程

1. 调用 `list_platforms` 确认平台可用。
2. 调用 `open_login`，例如 `open_login(platform="xiaohongshu")`、`open_login(platform="x")` 或 `open_login(platform="maimai")`。
3. 在弹出的浏览器窗口中由用户自行完成登录（小红书可扫码，X 使用手机号、用户名/密码或第三方账号，脉脉使用其登录页方式）。保持窗口打开。
4. 调用 `check_login` 确认登录态。`open_login` 是唯一使用有窗口模式的工具；`check_login`、`search_posts` 与 `prepare_post` 都使用无头浏览器，如当前存在有窗口实例会自动切换到无头实例。
5. 不再需要浏览器时调用 `close_browser`；登录态已写入专用 profile，下次启动仍可复用。

`open_login` 返回结果包含 `auth_url`，并在 `message` 中明确给出授权 URL，类似 Google Cloud SDK 的登录提示。若浏览器窗口没有自动弹出，可以手动打开该 URL；登录必须发生在服务启动的专用 profile 浏览器中，日常浏览器里的登录不会被服务读取。

登录完成后即使手动关闭了浏览器，`check_login` 也会启动无头实例读取 profile 判定登录态，并保持该无头实例运行供后续操作复用。除 `open_login` 外不再使用有窗口模式。

## 发帖（X，默认 dry run）

准备草稿，默认不发布：

```json
{
  "platform": "x",
  "text": "帖子正文",
  "media_paths": ["C:/path/to/photo.png"],
  "dry_run": true
}
```

用户明确说“允许发帖”“可以发帖”“确认发布”等授权语后，真正发布：

```json
{
  "platform": "x",
  "text": "帖子正文",
  "media_paths": ["C:/path/to/photo.png"],
  "dry_run": false
}
```

如果已经通过 dry run 填好草稿，也可以不传 `text` / `media_paths`，直接传 `dry_run: false` 提交当前编辑器中的草稿。

行为约定：

- 使用 Playwright 通过 CDP 操作已登录的专用 profile 浏览器，打开发帖编辑器并填入文字与媒体。
- 适配 X 当前新版编辑器和旧版 `data-testid` 编辑器：优先查找 `[role="dialog"] textarea`，并保留旧版选择器兜底。
- 默认 `dry_run=true`，**不点击 Post / 发帖按钮**，返回 `published: false`；浏览器窗口保持打开，由用户检查后手动发布。
- 仅当用户明确授权时才传 `dry_run=false`；工具会查找并点击 Post / 发帖按钮，等待编辑器关闭后返回 `published: true`。若点击后无法确认结果，会报错且不会自动重试，避免重复发帖。
- 如果编辑器中已有未发送内容且与本次 `text` 不一致，会拒绝覆盖并返回错误。
- dry run 时 `text` 与 `media_paths` 至少提供一项；`media_paths` 最多 4 个本机文件路径，实际格式与大小限制由 X 编辑器校验。
- 如果未登录 X，会返回错误并提示先调用 `open_login(platform="x")`。

## 搜索与结构化 Markdown

调用示例：

```json
{
  "platform": "xiaohongshu",
  "query": "咖啡",
  "limit": 10
}
```

- 支持平台：`xiaohongshu`、`x` 与 `maimai`。
- 搜索前会检查平台登录态；未登录时提示先调用 `open_login`。
- 使用已登录的无头专用 profile 浏览器，优先复用已有搜索标签页；小红书从首页搜索框输入关键词提交，再通过 UI 滚动加载，不会干扰当前发帖草稿；脉脉直接打开搜索中心网页并滚动加载动态结果。
- `limit` 默认 10，最大 50；达到指定数量或页面无法继续加载时停止。
- 结果以帖子为粒度，字段包括：平台、帖子 ID、链接、作者、标题、正文/摘要、发布时间、互动数据、媒体链接。
- 默认 Markdown 输出到 `~/.social-mcp/exports/<platform>-<时间戳>-<关键词>.md`；`output_path` 可指定文件或已存在的目录。
- Markdown 包含 YAML front matter 与每条帖子的独立小节，便于人类阅读和后续程序解析。
- X 抓取搜索结果中的推文正文与互动数据；小红书抓取搜索结果卡片中的标题、作者、互动数据、封面与链接，不额外打开笔记详情页；脉脉抓取动态搜索卡片中的作者、正文、互动数据以及动态链接，不额外打开动态详情页。
- 类人交互由 myuri 提供：鼠标轨迹、点击、粘贴与滚轮加载采用随机停顿和分段滚动，避免固定机械节奏；不会自动绕过验证码或自动重试发布。
- 页面返回 403/429 或出现验证码挑战时直接报错并提示人工处理，不返回原始页面 HTML。

搜索实现位于 `src/social_mcp/platforms/x.py`、`src/social_mcp/platforms/xiaohongshu.py`、`src/social_mcp/platforms/maimai.py` 与 `src/social_mcp/services/search.py`。

## 浏览器与 profile

- **复用本机浏览器**：按常见安装位置探测 Chrome、Edge、Chromium，也可用 `SOCIAL_MCP_BROWSER_PATH`（或 `CHROME_EXECUTABLE_PATH`）指定可执行文件。Playwright 只作为 CDP 客户端，不需要运行 `playwright install`。
- **独立 profile**：位于 `~/.social-mcp/profiles/<浏览器名>`，例如 `~/.social-mcp/profiles/chrome`。与用户日常浏览器配置完全隔离，服务绝不读写日常 profile。
- **分离进程与端口自发现**：浏览器以分离进程启动，通过 `--remote-debugging-port=0` 让 Chromium 自选端口；实际端口从 profile 下的 `DevToolsActivePort` 读取。
- **登录态持久化**：cookie 保存在专用 profile 中。Chrome 与 Edge 使用不同子目录，切换浏览器不会共享登录态。
- **运行模式**：`open_login` 使用有窗口模式供用户手动登录；其余浏览器操作（`check_login`、`search_posts`、`prepare_post`）默认使用 `--headless=new` 无头模式。
- **敏感数据**：profile 内含登录 cookie，不要复制、提交或外传。工具返回不包含任何 cookie 值。
- **类人交互依赖**：浏览器运行时使用 async Playwright 客户端，类人输入层使用 `myuri`（LGPL-3.0-or-later，独立安装的第三方依赖）；服务本体仍为 MIT 许可。

## 风控与行为约定

- 复用真实本机 Chrome / Edge / Chromium 与其专用 profile，不注入 stealth 脚本，不伪造 UA、Canvas 或 WebGL 指纹，避免补丁与真实环境不一致。
- 搜索滚动、编辑器点击与发帖按钮点击加入随机停顿与分段操作，降低固定节奏特征。
- 页面返回 403/429 或出现 Cloudflare、Arkose 等验证挑战时直接报错并提示人工检查网络出口、登录态与验证页面，不自动绕过、不自动重试发布。
- 搜索层带持久化限流与缓存：同一平台默认间隔 20 秒、每小时最多 12 次、每日最多 40 次；相同查询默认缓存 15 分钟；命中风控或验证挑战后默认冷却 30 分钟，冷却期内不访问站点。状态文件位于 `SOCIAL_MCP_HOME/search-state.json`。\n- 小红书返回网络风控页（如 `error_code=300012`）时直接提示出口 IP/网络被拦截，不把它误报为登录失效；搜索优先走首页搜索框输入并回车，失败时才回退到搜索页 URL。
- 出口 IP 由系统网络或 `SOCIAL_MCP_PROXY` 决定；服务不判断 IP 声誉，也不自动切换代理。

## 环境变量

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `SOCIAL_MCP_HOME` | `~/.social-mcp` | 数据目录，包含 profile、浏览器日志与实例状态 |
| `SOCIAL_MCP_BROWSER_PATH` | 自动探测 | 指定浏览器可执行文件路径；兼容 `CHROME_EXECUTABLE_PATH` |
| `SOCIAL_MCP_PROXY` | 自动读取系统/环境代理 | 强制浏览器使用指定代理，例如 `http://127.0.0.1:7897`；不设置时读取系统或环境代理 |
| `SOCIAL_MCP_DIRECT_DOMAINS` | `xiaohongshu.com,*.xiaohongshu.com,xhscdn.com,*.xhscdn.com,xhslink.com,*.xhslink.com,maimai.cn,*.maimai.cn,taou.com,*.taou.com` | 代理存在时强制直连的域名列表，逗号或分号分隔；设为空字符串可关闭默认直连 |
| `SOCIAL_MCP_SEARCH_MIN_INTERVAL` | `20` | 同一平台两次搜索之间的最小间隔，单位秒 |
| `SOCIAL_MCP_SEARCH_HOURLY_LIMIT` | `12` | 每小时搜索次数上限，设为 `0` 可关闭 |
| `SOCIAL_MCP_SEARCH_DAILY_LIMIT` | `40` | 每 24 小时搜索次数上限，设为 `0` 可关闭 |
| `SOCIAL_MCP_SEARCH_CACHE_TTL` | `900` | 相同平台、关键词和 limit 的结果缓存时间，单位秒；设为 `0` 关闭缓存 |
| `SOCIAL_MCP_RISK_COOLDOWN` | `1800` | 触发风控或验证挑战后的冷却时间，单位秒；设为 `0` 关闭 |

## 简易安装（无需克隆）

服务本体是一个 Python 包，通过 stdio 与 MCP 宿主通信。推荐使用 [uv](https://docs.astral.sh/uv/)，但 `uvx` 不是运行前提：任何能启动 Python 或已安装的 `social-mcp` 可执行文件的 MCP 宿主都可以运行本服务。本机始终需要已安装的 Chrome / Edge / Chromium。

安装 uv：

```powershell
# Windows PowerShell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

```shell
# macOS / Linux
curl -LsSf https://astral.sh/uv/install.sh | sh
```

### 方式一：零安装，直接让 MCP 宿主通过 uvx 运行

不需要克隆仓库，也不需要手动 `pip install`。在 MCP 宿主的配置中加入：

```json
{
  "mcpServers": {
    "social-mcp": {
      "command": "uvx",
      "args": ["social-mcp", "serve"]
    }
  }
}
```

不同宿主的配置键名可能不同，把上面的 `command` 与 `args` 放到宿主对应的 MCP 服务器配置位置即可。`uvx` 会缓存运行环境，首次启动稍慢，后续复用缓存。

也可以手动验证：

```shell
uvx social-mcp --version
uvx social-mcp doctor
```

### 方式二：全局安装命令

```shell
uv tool install social-mcp
social-mcp --version
social-mcp doctor
```

如果只安装了 `uv` 而没有 `uvx` 别名，也可以使用：

```shell
uv tool run social-mcp serve
```

全局安装后，MCP 宿主配置中的命令简化为：

```json
{
  "mcpServers": {
    "social-mcp": {
      "command": "social-mcp",
      "args": []
    }
  }
}
```

升级全局安装：

```shell
uv tool upgrade social-mcp
```

### 方式三：没有 uv 时，使用 pipx

```shell
pipx install social-mcp
social-mcp serve
```

需要 Python 3.11+ 与 pipx。MCP 宿主配置中的 `command` 使用 `social-mcp`，`args` 使用 `["serve"]`。

### 方式四：只用 Python venv 与 pip

```shell
# macOS / Linux
python3.11 -m venv ~/.social-mcp-venv
~/.social-mcp-venv/bin/python -m pip install social-mcp
~/.social-mcp-venv/bin/python -m social_mcp serve
```

```powershell
# Windows PowerShell
py -3.11 -m venv "$HOME\.social-mcp-venv"
& "$HOME\.social-mcp-venv\Scripts\python.exe" -m pip install social-mcp
& "$HOME\.social-mcp-venv\Scripts\python.exe" -m social_mcp serve
```

MCP 宿主配置中 `command` 使用该 venv 的 Python 绝对路径，`args` 使用 `["-m", "social_mcp", "serve"]`，或直接使用 venv 中的 `social-mcp` / `social-mcp.exe` 可执行文件。

## 复制给 Agent 的接入 Prompt

把下面这段直接发给你正在使用的 Codex、Claude Code、Cursor、OpenCode 等智能体，让它自己完成 MCP 接入：

```text
请帮我接入名为 social-mcp 的 MCP 服务。

推荐启动命令（如果 uvx 可用）：
- command: uvx
- args: ["social-mcp", "serve"]

请按以下要求完成接入：
1. 先检查本机可用的运行器，优先级：uvx、uv（uv tool run）、pipx、Python 3.11+ venv。不要假设 uvx 一定存在。
2. 如果没有任何可用运行器，请停下来告诉我需要安装什么，不要改动无关环境。
3. 选择你验证可用的方式启动 social-mcp，可以使用：
   - uvx: uvx social-mcp serve
   - uv: uv tool run social-mcp serve
   - pipx: pipx run social-mcp serve
   - venv: 用 venv 的 python -m pip install social-mcp，再用该 venv 的 python -m social_mcp serve
4. 按你所在客户端自己的 MCP 配置方式，把 social-mcp 注册到用户级或全局配置：
   - 优先检查并使用客户端自带的 MCP 管理命令或配置文件，例如 `codex mcp add` 或其他等价的 CLI 命令。
   - 如果客户端没有管理命令，把实际可用的 command 和 args 写入对应的 MCP 配置文件，或输出正确的配置片段让我确认。
   - 服务名使用 social-mcp。
5. 不要创建重复的 social-mcp 配置，也不要修改其他无关的 MCP 配置；已有同名配置时更新它。
6. 注册完成后用你实际采用的启动命令验证 --version 与 doctor。
7. 如果 doctor 没有检测到 Chrome、Edge 或 Chromium，请提醒我安装浏览器或设置 SOCIAL_MCP_BROWSER_PATH。
8. 最后告诉我改动了哪个配置文件、实际使用的启动命令、注册结果，以及是否需要重启当前会话。
```

## 从源码启动

要求 Python 3.11+ 与 uv。

```shell
uv sync
uv run social-mcp --help
uv run social-mcp doctor
uv run social-mcp
```

`social-mcp` 无参数时默认以 stdio 启动 MCP 服务；`social-mcp serve` 等价。仓库内运行时可使用 `uv run python -m social_mcp`。

`doctor` 会输出浏览器探测结果、专用 profile 路径与当前运行实例，不启动浏览器。

## 开发与验证

```shell
uv run ruff check .
uv run ruff format --check .
uv run pyright
uv run pytest
```

默认测试完全离线。真实浏览器集成测试验证启动、CDP 接入、profile 跨重启持久化，以及 X 新旧编辑器在真实 Chromium 中的文字填入，默认跳过，显式运行：

```shell
SOCIAL_MCP_INTEGRATION=1 uv run pytest -m browser
```

PowerShell：

```powershell
$env:SOCIAL_MCP_INTEGRATION = "1"; uv run pytest -m browser
```

## 已知限制

- 搜索依赖已登录的浏览器与平台页面结构；平台改版后需要更新对应适配器选择器。
- 小红书搜索结果卡片不包含完整正文，当前只抓取卡片层信息；如需完整正文需要额外访问笔记详情页。
- 发帖仅支持 X 的界面自动化；默认 dry run，用户明确授权后才真正发布；小红书发帖尚未适配。
- X 页面结构变化可能导致编辑器选择器失效，需要更新 `src/social_mcp/platforms/x.py` 中的选择器并补充测试。
- 小红书游客态也会下发 `web_session`，所以登录态通过 `/explore` 页面状态 `window.__INITIAL_STATE__.user.loggedIn`（辅以 `userInfo.guest` 与 DOM 标记）判定；X 通过 `auth_token` cookie 判定；脉脉要求同时存在有效的 `u` 与 `access_token` cookie，单独的 `session` 在游客态也会下发。平台调整登录机制后需要同步更新适配器。
- 脉脉动态搜索结果的链接依赖页面 React 内部属性中的 `fid`/`efid`，页面改版后可能需要更新 `src/social_mcp/platforms/maimai.py` 的选择器与提取逻辑；当前未适配脉脉发帖。
- 浏览器自动化可能触发平台风控。登录必须由用户在可见窗口中手动完成，服务不保存账号密码，也不自动过验证码。
- 所有平台共用一个专用浏览器 profile；同一浏览器内同时登录多个平台，不同浏览器（Chrome / Edge）各自独立。
