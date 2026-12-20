"""登录与浏览器状态服务的离线测试，使用假浏览器上下文。"""

from __future__ import annotations

import contextlib
from pathlib import Path
from typing import Any

import pytest

from social_mcp.browser.launcher import Browser, Session
from social_mcp.errors import BrowserNotFoundError, PlatformError
from social_mcp.services import auth, runtime


class FakeLocator:
    def __init__(self, page: FakePage, selector: str) -> None:
        self.page = page
        self.selector = selector

    @property
    def first(self) -> FakeLocator:
        return self

    def is_visible(self) -> bool:
        return False


class FakePage:
    def __init__(self, state_logged_in: bool = False) -> None:
        self.url = "about:blank"
        self.goto_calls: list[str] = []
        self.front = False
        self.state_logged_in = state_logged_in
        self.closed = False

    def goto(self, url: str, **_: Any) -> None:
        self.url = url
        self.goto_calls.append(url)

    def bring_to_front(self) -> None:
        self.front = True

    def locator(self, selector: str) -> FakeLocator:
        return FakeLocator(self, selector)

    def wait_for_function(self, *_: Any, **__: Any) -> None:
        return None

    def evaluate(self, *_: Any, **__: Any) -> bool:
        return self.state_logged_in

    def close(self) -> None:
        self.closed = True


class FakeContext:
    def __init__(
        self, cookies: list[dict[str, Any]] | None = None, state_logged_in: bool = False
    ) -> None:
        self.pages: list[FakePage] = []
        self._cookies = cookies or []
        self.state_logged_in = state_logged_in

    def new_page(self) -> FakePage:
        page = FakePage(self.state_logged_in)
        self.pages.append(page)
        return page

    def cookies(self) -> list[dict[str, Any]]:
        return list(self._cookies)


def _fake_session() -> Session:
    return Session(Browser("chrome", Path("C:/fake/chrome.exe")), 9222, "ws://fake", True)


def test_platforms_payload(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SOCIAL_MCP_HOME", str(tmp_path))
    payload = auth.platforms_payload()
    assert [item["id"] for item in payload["platforms"]] == ["xiaohongshu", "x"]
    assert payload["profile_root"] == str(tmp_path / "profiles")


def test_open_login_launches_page_and_detects_after_login(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SOCIAL_MCP_HOME", str(tmp_path))
    session = _fake_session()
    context = FakeContext()
    monkeypatch.setattr(auth, "ensure_browser", lambda headed=True: session)

    @contextlib.contextmanager
    def fake_connected(_: Session):
        yield None, context, context.pages[0] if context.pages else None

    monkeypatch.setattr(auth, "connected", fake_connected)

    first = auth.open_login("xhs")
    assert first["logged_in"] is False
    assert first["action"] == "login_page_opened"
    assert first["auth_url"] == "https://www.xiaohongshu.com/login"
    assert first["auth_url"] in first["message"]
    assert context.pages[0].goto_calls == [
        "https://www.xiaohongshu.com/explore",
        "https://www.xiaohongshu.com/login",
    ]
    assert context.pages[0].front is True

    context.pages[0].state_logged_in = True
    second = auth.open_login("xiaohongshu")
    assert second["logged_in"] is True
    assert second["action"] == "already_logged_in"
    assert second["auth_url"] == "https://www.xiaohongshu.com/login"
    assert context.pages[0].url == "https://www.xiaohongshu.com/explore"


def test_open_login_returns_auth_url_when_browser_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail(headed: bool = True) -> None:
        raise BrowserNotFoundError("未检测到 Chrome、Edge 或 Chromium", "请安装浏览器")

    monkeypatch.setattr(auth, "ensure_browser", fail)
    result = auth.open_login("x")
    assert result["logged_in"] is False
    assert result["action"] == "browser_unavailable"
    assert result["auth_url"] == "https://x.com/i/flow/login"
    assert result["url"] == "https://x.com/i/flow/login"
    assert "授权 URL" in result["message"]
    assert result["auth_url"] in result["message"]
    assert result["warning"]


def test_open_login_unknown_platform_does_not_launch_browser(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail(*_args: Any, **_kwargs: Any) -> None:
        raise AssertionError("不应启动浏览器")

    monkeypatch.setattr(auth, "ensure_browser", fail)
    with pytest.raises(PlatformError):
        auth.open_login("unknown")


def test_check_login_uses_running_browser_without_closing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = _fake_session()
    context = FakeContext(
        [{"name": "auth_token", "value": "abc", "domain": ".x.com", "expires": -1}]
    )
    monkeypatch.setattr(auth, "current_session", lambda: session)

    @contextlib.contextmanager
    def fake_connected(_: Session):
        yield None, context, FakePage()

    monkeypatch.setattr(auth, "connected", fake_connected)
    stopped: list[bool] = []
    monkeypatch.setattr(auth, "stop_browser", lambda: stopped.append(True) or True)

    result = auth.check_login("twitter")
    assert result["logged_in"] is True
    assert result["checked_with"] == "running_browser"
    assert stopped == []


def test_check_login_uses_temporary_headless_when_not_running(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = _fake_session()
    context = FakeContext()
    monkeypatch.setattr(auth, "current_session", lambda: None)
    monkeypatch.setattr(auth, "ensure_browser", lambda headed=False: session)

    @contextlib.contextmanager
    def fake_connected(_: Session):
        yield None, context, FakePage()

    monkeypatch.setattr(auth, "connected", fake_connected)
    stopped: list[bool] = []
    monkeypatch.setattr(auth, "stop_browser", lambda: stopped.append(True) or True)

    result = auth.check_login("xiaohongshu")
    assert result["logged_in"] is False
    assert result["checked_with"] == "temporary_headless"
    assert stopped == [True]


def test_browser_status_and_close(monkeypatch: pytest.MonkeyPatch) -> None:
    browser = Browser("chrome", Path("C:/fake/chrome.exe"))
    monkeypatch.setattr(runtime, "detect_browser", lambda: browser)
    monkeypatch.setattr(runtime, "current_session", lambda: None)
    monkeypatch.setattr(runtime, "stop_browser", lambda: False)

    status = runtime.browser_status()
    assert status["running"] is False
    assert status["browser"] == "Chrome"
    assert status["executable"] == str(Path("C:/fake/chrome.exe"))
    assert status["error"] is None

    closed = runtime.close_browser()
    assert closed["closed"] is False
