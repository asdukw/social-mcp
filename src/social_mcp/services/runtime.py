"""浏览器运行时：串行锁、CDP 连接、实例状态与关闭。"""

from __future__ import annotations

import contextlib
import os
import threading
from collections.abc import Iterator
from typing import Any

from .. import config
from ..browser.launcher import (
    Session,
    connect,
    current_session,
    detect_browser,
    stop_browser,
)
from ..errors import SocialMcpError
from ..platforms import PlatformAdapter

RUNTIME_LOCK = threading.RLock()


@contextlib.contextmanager
def connected(session: Session) -> Iterator[tuple[Any, Any, Any]]:
    """接入后台浏览器；退出时只断开 CDP 客户端，不关闭浏览器进程。"""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        browser, context, page = connect(playwright, session)
        yield browser, context, page


def find_platform_page(context: Any, adapter: PlatformAdapter) -> Any | None:
    for page in context.pages:
        try:
            if adapter.matches_url(page.url):
                return page
        except Exception:
            continue
    return None


def browser_status() -> dict[str, Any]:
    """返回浏览器与 profile 的当前状态，不启动浏览器。"""
    error: str | None = None
    detected = None
    try:
        detected = detect_browser()
    except SocialMcpError as exc:
        error = str(exc)

    live = current_session()
    browser = live.browser if live is not None else detected
    return {
        "running": live is not None,
        "browser": browser.label if browser is not None else None,
        "executable": str(browser.path) if browser is not None else None,
        "profile": str(browser.profile_dir) if browser is not None else None,
        "profile_root": str(config.profile_root()),
        "home": str(config.home_dir()),
        "port": live.port if live is not None else None,
        "headed": live.headed if live is not None else None,
        "mode": live.mode_label if live is not None else None,
        "proxy_configured": bool(os.environ.get("SOCIAL_MCP_PROXY", "").strip()),
        "error": error,
    }


def close_browser() -> dict[str, Any]:
    """关闭后台浏览器；profile 与登录态保留。"""
    with RUNTIME_LOCK:
        closed = stop_browser()
        return {
            "closed": closed,
            "message": (
                "已关闭后台浏览器，登录态保留在 profile 中。"
                if closed
                else "当前没有运行中的后台浏览器。"
            ),
        }
