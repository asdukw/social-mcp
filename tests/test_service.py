"""登录与浏览器状态服务的离线测试，使用假浏览器上下文。"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator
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

    async def is_visible(self) -> bool:
        return False

    async def count(self) -> int:
        return 0


class FakePage:
    def __init__(self, state_logged_in: bool = False) -> None:
        self.url = "about:blank"
        self.goto_calls: list[str] = []
        self.front = False
        self.state_logged_in = state_logged_in
        self.closed = False

    async def goto(self, url: str, **_: Any) -> None:
        self.url = url
        self.goto_calls.append(url)

    async def bring_to_front(self) -> None:
        self.front = True

    def locator(self, selector: str) -> FakeLocator:
        return FakeLocator(self, selector)

    async def wait_for_function(self, *_: Any, **__: Any) -> None:
        return None

    async def evaluate(self, *_: Any, **__: Any) -> bool:
        return self.state_logged_in

    async def close(self) -> None:
        self.closed = True

    async def wait_for_timeout(self, _: int) -> None:
        return None


class FakeContext:
    def __init__(
        self, cookies: list[dict[str, Any]] | None = None, state_logged_in: bool = False
    ) -> None:
        self.pages: list[FakePage] = []
        self._cookies = cookies or []
        self.state_logged_in = state_logged_in

    async def new_page(self) -> FakePage:
        page = FakePage(self.state_logged_in)
        self.pages.append(page)
        return page

    async def cookies(self) -> list[dict[str, Any]]:
        return list(self._cookies)


def _fake_session(headed: bool = True) -> Session:
    return Session(Browser("chrome", Path("C:/fake/chrome.exe")), 9222, "ws://fake", headed)


def _fake_connected(context: FakeContext):
    @contextlib.asynccontextmanager
    async def fake_connected(_: Session) -> AsyncIterator[tuple[Any, Any, Any]]:
        yield None, context, context.pages[0] if context.pages else None

    return fake_connected


def _async_browser_factory(session: Session):
    async def ensure(headed: bool = True) -> Session:
        return session

    return ensure


def test_platforms_payload(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SOCIAL_MCP_HOME", str(tmp_path))
    payload = auth.platforms_payload()
    assert [item["id"] for item in payload["platforms"]] == ["xiaohongshu", "x", "maimai"]
    assert payload["profile_root"] == str(tmp_path / "profiles")


def test_open_login_launches_page_and_detects_after_login(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def run() -> None:
        monkeypatch.setenv("SOCIAL_MCP_HOME", str(tmp_path))
        session = _fake_session()
        context = FakeContext()
        calls: list[bool] = []

        async def ensure(headed: bool = False) -> Session:
            calls.append(headed)
            return session

        monkeypatch.setattr(auth, "ensure_browser", ensure)
        monkeypatch.setattr(auth, "connected", _fake_connected(context))

        first = await auth.open_login("xhs")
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
        second = await auth.open_login("xiaohongshu")
        assert second["logged_in"] is True
        assert second["action"] == "already_logged_in"
        assert second["auth_url"] == "https://www.xiaohongshu.com/login"
        assert context.pages[0].url == "https://www.xiaohongshu.com/explore"
        assert calls == [True, True]

    asyncio.run(run())


def test_open_login_returns_auth_url_when_browser_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        async def fail(headed: bool = True) -> None:
            raise BrowserNotFoundError("未检测到 Chrome、Edge 或 Chromium", "请安装浏览器")

        monkeypatch.setattr(auth, "ensure_browser", fail)
        result = await auth.open_login("x")
        assert result["logged_in"] is False
        assert result["action"] == "browser_unavailable"
        assert result["auth_url"] == "https://x.com/i/flow/login"
        assert result["url"] == "https://x.com/i/flow/login"
        assert "授权 URL" in result["message"]
        assert result["auth_url"] in result["message"]
        assert result["warning"]

    asyncio.run(run())


def test_open_login_unknown_platform_does_not_launch_browser(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        async def fail(*_args: Any, **_kwargs: Any) -> None:
            raise AssertionError("不应启动浏览器")

        monkeypatch.setattr(auth, "ensure_browser", fail)
        with pytest.raises(PlatformError):
            await auth.open_login("unknown")

    asyncio.run(run())


def test_check_login_uses_running_browser_without_closing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        session = _fake_session(headed=False)
        context = FakeContext(
            [{"name": "auth_token", "value": "abc", "domain": ".x.com", "expires": -1}]
        )
        monkeypatch.setattr(auth, "current_session", lambda: session)
        monkeypatch.setattr(auth, "connected", _fake_connected(context))

        result = await auth.check_login("twitter")
        assert result["logged_in"] is True
        assert result["checked_with"] == "running_browser"

    asyncio.run(run())


def test_check_login_launches_headless_browser_when_not_running(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        session = Session(Browser("chrome", Path("C:/fake/chrome.exe")), 9222, "ws://fake", False)
        context = FakeContext()
        calls: list[bool] = []

        async def ensure(headed: bool = False) -> Session:
            calls.append(headed)
            return session

        monkeypatch.setattr(auth, "current_session", lambda: None)
        monkeypatch.setattr(auth, "ensure_browser", ensure)
        monkeypatch.setattr(auth, "connected", _fake_connected(context))

        result = await auth.check_login("xiaohongshu")
        assert result["logged_in"] is False
        assert result["checked_with"] == "launched_browser"
        assert calls == [False]

    asyncio.run(run())


def test_check_login_switches_headed_session_to_headless(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        headed = _fake_session()
        headless = Session(Browser("chrome", Path("C:/fake/chrome.exe")), 9223, "ws://fake", False)
        context = FakeContext()
        calls: list[bool] = []

        async def ensure(headed: bool = False) -> Session:
            calls.append(headed)
            return headless

        monkeypatch.setattr(auth, "current_session", lambda: headed)
        monkeypatch.setattr(auth, "ensure_browser", ensure)
        monkeypatch.setattr(auth, "connected", _fake_connected(context))

        result = await auth.check_login("maimai")
        assert result["logged_in"] is False
        assert result["checked_with"] == "launched_browser"
        assert calls == [False]

    asyncio.run(run())


def test_browser_status_and_close(monkeypatch: pytest.MonkeyPatch) -> None:
    async def run() -> None:
        browser = Browser("chrome", Path("C:/fake/chrome.exe"))
        monkeypatch.setattr(runtime, "detect_browser", lambda: browser)
        monkeypatch.setattr(runtime, "current_session", lambda: None)

        async def fake_stop() -> bool:
            return False

        monkeypatch.setattr(runtime, "stop_browser", fake_stop)

        status = runtime.browser_status()
        assert status["running"] is False
        assert status["browser"] == "Chrome"
        assert status["executable"] == str(Path("C:/fake/chrome.exe"))
        assert status["error"] is None

        closed = await runtime.close_browser()
        assert closed["closed"] is False

    asyncio.run(run())
