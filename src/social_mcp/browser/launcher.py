"""复用本机 Chrome / Edge / Chromium 的浏览器后端。

实现方式与 ``bb-sync`` 的浏览器后端一致：

- 只使用用户电脑上已安装的 Chromium 内核浏览器，不下载 Playwright 浏览器；
- 浏览器以分离进程启动，监听随机 CDP 端口，Playwright 只作为 CDP 客户端接入；
- ``--user-data-dir`` 指向 ``~/.social-mcp/profiles/<浏览器>`` 的独立 profile，
  与用户日常浏览器配置完全隔离，但登录态会持久化在这个 profile 中；
- 实际端口由浏览器写入 profile 下的 ``DevToolsActivePort``，无需手动分配端口。
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import shutil
import subprocess
import sys
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from urllib import request

from .. import config
from ..errors import BrowserNotFoundError, BrowserStartError

IS_WIN = sys.platform.startswith("win")
IS_MACOS = sys.platform == "darwin"

logger = logging.getLogger("social_mcp.browser")
PORT_FILE_NAME = "DevToolsActivePort"
_LOCAL_BYPASS = ("localhost", "127.0.0.1", "[::1]")
_DEFAULT_DIRECT_DOMAINS = (
    "xiaohongshu.com",
    "*.xiaohongshu.com",
    "xhscdn.com",
    "*.xhscdn.com",
    "xhslink.com",
    "*.xhslink.com",
    "maimai.cn",
    "*.maimai.cn",
    "taou.com",
    "*.taou.com",
)


@dataclass(frozen=True, slots=True)
class Browser:
    """一个可用的本机 Chromium 内核浏览器。"""

    name: str
    path: Path

    @property
    def label(self) -> str:
        return {"edge": "Edge", "chromium": "Chromium"}.get(self.name, "Chrome")

    @property
    def profile_dir(self) -> Path:
        """该浏览器在本服务中的专用 profile 目录。"""
        return config.profile_root() / self.name


@dataclass(frozen=True, slots=True)
class Session:
    """一个正在运行的后台浏览器实例。"""

    browser: Browser
    port: int
    ws_url: str
    headed: bool

    @property
    def mode_label(self) -> str:
        return "有窗口模式" if self.headed else "静默无窗口"


def browser_install_hint() -> str:
    if IS_MACOS:
        return "安装 Google Chrome、Microsoft Edge 或 Chromium；自定义位置时设置 SOCIAL_MCP_BROWSER_PATH"
    if IS_WIN:
        return "安装 Google Chrome 或使用系统自带的 Edge；自定义位置时设置 SOCIAL_MCP_BROWSER_PATH"
    return (
        "安装 Google Chrome、Chromium 或 Microsoft Edge；自定义位置时设置 SOCIAL_MCP_BROWSER_PATH"
    )


def _candidate_paths() -> Iterator[tuple[str, Path]]:
    if IS_WIN:
        roots = [
            os.environ.get("PROGRAMFILES", r"C:\Program Files"),
            os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)"),
            os.environ.get("LOCALAPPDATA", ""),
        ]
        relative = (
            ("chrome", r"Google\Chrome\Application\chrome.exe"),
            ("edge", r"Microsoft\Edge\Application\msedge.exe"),
            ("chromium", r"Chromium\Application\chrome.exe"),
        )
        for name, rel in relative:
            for root in roots:
                if root:
                    yield name, Path(root) / rel
        return
    if IS_MACOS:
        apps = (Path("/Applications"), Path.home() / "Applications")
        relative = (
            ("chrome", "Google Chrome.app/Contents/MacOS/Google Chrome"),
            ("edge", "Microsoft Edge.app/Contents/MacOS/Microsoft Edge"),
            ("chromium", "Chromium.app/Contents/MacOS/Chromium"),
        )
        for name, rel in relative:
            for app in apps:
                yield name, app / rel
        return
    for name, command in (
        ("chrome", "google-chrome"),
        ("chrome", "google-chrome-stable"),
        ("chromium", "chromium"),
        ("chromium", "chromium-browser"),
        ("edge", "microsoft-edge"),
        ("edge", "microsoft-edge-stable"),
    ):
        found = shutil.which(command)
        if found:
            yield name, Path(found)


def _browser_name(path: Path) -> str:
    lower = path.name.lower()
    if "edge" in lower:
        return "edge"
    if "chromium" in lower:
        return "chromium"
    return "chrome"


def detect_browser(explicit: str | None = None) -> Browser | None:
    """按显式路径 > 环境变量 > 常见安装位置的顺序探测浏览器。"""
    override = (
        explicit
        or os.environ.get("SOCIAL_MCP_BROWSER_PATH")
        or os.environ.get("CHROME_EXECUTABLE_PATH")
    )
    if override:
        candidate = Path(override).expanduser()
        if candidate.is_file():
            return Browser(_browser_name(candidate), candidate)
        raise BrowserNotFoundError(
            f"指定的浏览器不存在：{candidate}",
            "检查 SOCIAL_MCP_BROWSER_PATH / CHROME_EXECUTABLE_PATH 是否指向真实可执行文件",
        )
    for name, path in _candidate_paths():
        if path.is_file():
            return Browser(name, path)
    return None


def _normalize_proxy(server: str) -> str:
    value = server.strip()
    if not value:
        return ""
    if "://" not in value:
        value = f"http://{value}"
    return value


def _resolve_proxy() -> tuple[str, str]:
    """读取系统/环境代理，返回 (代理地址, 额外直连规则)。"""
    try:
        proxies = request.getproxies()
    except Exception:
        return "", ""
    server = str(
        proxies.get("https")
        or proxies.get("http")
        or proxies.get("socks5")
        or proxies.get("socks")
        or ""
    ).strip()
    no_proxy = str(proxies.get("no") or "").strip()
    return _normalize_proxy(server), no_proxy


def _split_domains(raw: str) -> list[str]:
    return [
        part.strip()
        for part in raw.replace(";", ",").split(",")
        if part.strip() and part.strip() != "<local>"
    ]


def _launch_args(browser: Browser, headed: bool) -> list[str]:
    """组装启动参数（纯函数，便于单元测试）。"""
    args = [
        str(browser.path),
        "--remote-debugging-port=0",
        f"--user-data-dir={browser.profile_dir}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-background-networking",
        "--disable-blink-features=AutomationControlled",
        "--window-size=1440,960",
    ]
    explicit = os.environ.get("SOCIAL_MCP_PROXY", "").strip()
    if explicit:
        proxy_server = _normalize_proxy(explicit)
        no_proxy = os.environ.get("NO_PROXY") or os.environ.get("no_proxy") or ""
    else:
        proxy_server, no_proxy = _resolve_proxy()
    if proxy_server:
        args.append(f"--proxy-server={proxy_server}")
        bypass: list[str] = list(_LOCAL_BYPASS)
        bypass.extend(_split_domains(no_proxy))
        direct_raw = os.environ.get("SOCIAL_MCP_DIRECT_DOMAINS", ",".join(_DEFAULT_DIRECT_DOMAINS))
        bypass.extend(_split_domains(direct_raw))
        unique = list(dict.fromkeys(entry for entry in bypass if entry))
        if unique:
            args.append("--proxy-bypass-list=" + ";".join(unique))
    if not headed:
        args.append("--headless=new")
    args.append("about:blank")
    return args


def _read_port_file(profile: Path) -> tuple[int, str] | None:
    try:
        lines = (profile / PORT_FILE_NAME).read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return None
    if len(lines) < 2:
        return None
    try:
        return int(lines[0].strip()), lines[1].strip()
    except ValueError:
        return None


_NO_PROXY_OPENER = request.build_opener(request.ProxyHandler({}))


def _probe(port: int, timeout: float = 2.0) -> dict[str, object] | None:
    """访问 CDP 的 /json/version，确认端口上确实是存活的浏览器。"""
    try:
        with _NO_PROXY_OPENER.open(
            f"http://127.0.0.1:{port}/json/version", timeout=timeout
        ) as response:
            data = json.loads(response.read().decode("utf-8", "ignore"))
    except Exception:
        return None
    return data if isinstance(data, dict) else None


def _load_state() -> dict[str, object]:
    try:
        data = json.loads(config.state_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_state(session: Session) -> None:
    payload = {
        "tool": "social-mcp",
        "schema": 1,
        "browser": session.browser.name,
        "executable": str(session.browser.path),
        "profile": str(session.browser.profile_dir),
        "port": session.port,
        "headed": session.headed,
        "recorded_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
    }
    try:
        path = config.state_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except OSError as exc:
        logger.warning("写入浏览器状态失败（不影响使用）：%s", exc)


def _clear_state() -> None:
    with contextlib.suppress(OSError):
        config.state_file().unlink(missing_ok=True)


def _browser_from_state() -> Browser | None:
    state = _load_state()
    name = state.get("browser")
    raw_path = state.get("executable")
    if not isinstance(name, str) or not isinstance(raw_path, str):
        return None
    path = Path(raw_path)
    if name not in {"chrome", "edge", "chromium"} or not path.is_file():
        return None
    return Browser(name, path)


def _same_path(left: Path, right: Path) -> bool:
    return os.path.normcase(os.path.abspath(str(left))) == os.path.normcase(
        os.path.abspath(str(right))
    )


def current_session() -> Session | None:
    """返回当前存活的后台浏览器实例；没有在跑则返回 None。"""
    candidates: list[Browser] = []
    from_state = _browser_from_state()
    if from_state is not None:
        candidates.append(from_state)
    try:
        detected = detect_browser()
    except BrowserNotFoundError:
        detected = None
    if detected is not None and not any(
        _same_path(detected.path, item.path) for item in candidates
    ):
        candidates.append(detected)

    state = _load_state()
    for browser in candidates:
        info = _read_port_file(browser.profile_dir)
        if info is None:
            continue
        port, ws_path = info
        if _probe(port) is None:
            continue
        headed = bool(state.get("headed")) if state.get("port") == port else False
        return Session(browser, port, f"ws://127.0.0.1:{port}{ws_path}", headed)
    return None


def _launch(browser: Browser, headed: bool, wait: float = 60.0) -> Session:
    profile = browser.profile_dir
    profile.mkdir(parents=True, exist_ok=True)
    with contextlib.suppress(OSError):
        (profile / PORT_FILE_NAME).unlink(missing_ok=True)

    log_path = config.browser_log()
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with open(log_path, "a", encoding="utf-8") as log_file:
        flags = 0
        if IS_WIN:
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(
                subprocess, "CREATE_NEW_PROCESS_GROUP", 0
            )
        subprocess.Popen(
            _launch_args(browser, headed),
            stdout=log_file,
            stderr=log_file,
            stdin=subprocess.DEVNULL,
            creationflags=flags,
            start_new_session=not IS_WIN,
        )

    deadline = time.monotonic() + wait
    while time.monotonic() < deadline:
        info = _read_port_file(profile)
        if info is not None and _probe(info[0]) is not None:
            port, ws_path = info
            return Session(browser, port, f"ws://127.0.0.1:{port}{ws_path}", headed)
        time.sleep(0.25)
    raise BrowserStartError(
        f"{browser.label} 启动超时（{wait:.0f} 秒）",
        f"查看日志 {log_path}；确认浏览器没有被安全软件拦截，或手动打开一次后重试",
    )


async def ensure_browser(headed: bool = False) -> Session:
    """确保存在一个可用的专用 profile 浏览器实例，并返回它。"""
    browser = detect_browser()
    if browser is None:
        raise BrowserNotFoundError("未检测到 Chrome、Edge 或 Chromium", browser_install_hint())

    live = current_session()
    if live is not None:
        if _same_path(live.browser.path, browser.path) and live.headed == headed:
            logger.info(
                "复用已在运行的 %s（%s，端口 %s）", browser.label, live.mode_label, live.port
            )
            _write_state(live)
            return live
        logger.info("运行方式或浏览器变化，重启已有实例")
        await stop_browser()

    logger.info("启动 %s（有窗口=%s，profile=%s）", browser.label, headed, browser.profile_dir)
    session = _launch(browser, headed)
    _write_state(session)
    logger.info("%s 就绪（%s，端口 %s）", browser.label, session.mode_label, session.port)
    return session


async def stop_browser() -> bool:
    """关闭后台浏览器实例，登录态保留在 profile 中。"""
    session = current_session()
    if session is None:
        _clear_state()
        return False

    from playwright.async_api import async_playwright

    try:
        async with async_playwright() as playwright:
            browser = await playwright.chromium.connect_over_cdp(session.ws_url, timeout=20000)
            cdp_session = await browser.new_browser_cdp_session()
            await cdp_session.send("Browser.close")
    except Exception as exc:
        logger.warning("关闭浏览器失败：%s", exc)
        return False

    deadline = time.monotonic() + 10
    while time.monotonic() < deadline and _probe(session.port, timeout=1.0) is not None:
        await asyncio.sleep(0.25)
    with contextlib.suppress(OSError):
        (session.browser.profile_dir / PORT_FILE_NAME).unlink(missing_ok=True)
    _clear_state()
    logger.info("已关闭后台浏览器，登录态保留在 profile")
    return True


def _ensure_loopback_no_proxy() -> None:
    current = os.environ.get("NO_PROXY", "")
    parts = [part.strip() for part in current.split(",") if part.strip()]
    for host in ("127.0.0.1", "localhost"):
        if host not in parts:
            parts.insert(0, host)
    value = ",".join(parts)
    os.environ["NO_PROXY"] = value
    os.environ["no_proxy"] = value


async def connect(playwright, session: Session):
    """作为 CDP 客户端接入后台浏览器，返回 ``(browser, context, page)``。"""
    _ensure_loopback_no_proxy()
    browser = await playwright.chromium.connect_over_cdp(session.ws_url, timeout=60000)
    context = browser.contexts[0] if browser.contexts else await browser.new_context()
    page = context.pages[0] if context.pages else await context.new_page()
    return browser, context, page


__all__ = [
    "Browser",
    "PORT_FILE_NAME",
    "Session",
    "browser_install_hint",
    "connect",
    "current_session",
    "detect_browser",
    "ensure_browser",
    "stop_browser",
]
