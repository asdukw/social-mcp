"""本机 Chromium 浏览器启动与 CDP 连接。"""

from .launcher import (
    Browser,
    Session,
    browser_install_hint,
    connect,
    current_session,
    detect_browser,
    ensure_browser,
    stop_browser,
)

__all__ = [
    "Browser",
    "Session",
    "browser_install_hint",
    "connect",
    "current_session",
    "detect_browser",
    "ensure_browser",
    "stop_browser",
]
