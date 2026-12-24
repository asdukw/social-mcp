"""草稿式发帖服务的离线测试，使用假浏览器页面。"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from social_mcp.browser.launcher import Browser, Session
from social_mcp.errors import PlatformError, SocialMcpError
from social_mcp.platforms import x as x_platform
from social_mcp.services import posting

COMPOSER_SELECTOR = '[role="dialog"] textarea'
MEDIA_INPUT_SELECTOR = '[role="dialog"] input[type="file"]'
PREVIEW_SELECTOR = '[role="dialog"] img[src^="blob:"]'
LEGACY_EDITOR_SELECTOR = '[data-testid="tweetTextarea_0"]'
POST_BUTTON_SELECTOR = '[role="dialog"] button'


class FakeLocator:
    def __init__(self, page: FakePage, selector: str) -> None:
        self.page = page
        self.selector = selector

    @property
    def first(self) -> FakeLocator:
        return self

    async def count(self) -> int:
        return 1 if self.selector in self.page.elements else 0

    async def is_visible(self) -> bool:
        return self.selector in self.page.visible

    async def click(self) -> None:
        self.page.clicked.append(self.selector)
        if self.selector == POST_BUTTON_SELECTOR:
            self.page.published = True

    async def fill(self, value: str) -> None:
        self.page.text = value

    async def input_value(self) -> str:
        return self.page.text

    async def inner_text(self) -> str:
        if self.selector == POST_BUTTON_SELECTOR:
            return self.page.button_label
        return self.page.text

    async def all(self) -> list[FakeLocator]:
        return [self] if await self.count() > 0 else []

    async def is_enabled(self) -> bool:
        return self.page.button_enabled

    async def get_attribute(self, _: str) -> str | None:
        return None

    async def wait_for(self, state: str, **_: Any) -> None:
        if state == "hidden" and self.page.published:
            return
        raise RuntimeError("not hidden")

    async def set_input_files(self, paths: list[str]) -> None:
        self.page.media_paths = list(paths)

    async def scroll_into_view_if_needed(self) -> None:
        return None

    async def bounding_box(self) -> dict[str, float] | None:
        return None


class FakeActions:
    def __init__(self, page: FakePage) -> None:
        self.page = page

    async def click(self, selector: str) -> None:
        await self.page.locator(selector).first.click()

    async def click_locator(self, locator: FakeLocator) -> None:
        await locator.click()

    async def paste(self, selector: str, text: str) -> None:
        self.page.clicked.append(selector)
        self.page.text = text

    async def scroll_page(self, distance: int = 1400) -> None:
        return None

    async def dispose(self) -> None:
        return None


class FakePage:
    def __init__(
        self,
        url: str = "https://x.com/compose/post",
        *,
        text: str = "",
        elements: set[str] | None = None,
        visible: set[str] | None = None,
    ) -> None:
        self.url = url
        self.text = text
        self.elements = elements if elements is not None else set()
        self.visible = visible if visible is not None else set()
        self.media_paths: list[str] = []
        self.clicked: list[str] = []
        self.front = False
        self.published = False
        self.button_label = "Post"
        self.button_enabled = True

    def locator(self, selector: str) -> FakeLocator:
        return FakeLocator(self, selector)

    async def goto(self, url: str, **_: Any) -> None:
        self.url = url

    async def wait_for_timeout(self, _: int) -> None:
        return None

    async def bring_to_front(self) -> None:
        self.front = True


class FakeContext:
    def __init__(self, pages: list[FakePage], cookies: list[dict[str, Any]] | None = None) -> None:
        self.pages = pages
        self._cookies = cookies or []

    async def cookies(self) -> list[dict[str, Any]]:
        return list(self._cookies)

    async def new_page(self) -> FakePage:
        page = FakePage()
        self.pages.append(page)
        return page


def _session() -> Session:
    return Session(Browser("chrome", Path("C:/fake/chrome.exe")), 9222, "ws://fake", False)


def _logged_in_cookie() -> dict[str, Any]:
    return {"name": "auth_token", "value": "abc", "domain": ".x.com", "expires": -1}


def _ensure_session():
    async def ensure(headed: bool = True) -> Session:
        return _session()

    return ensure


def _composer_page(*, with_preview: bool = True, **kwargs: Any) -> FakePage:
    elements = {COMPOSER_SELECTOR, MEDIA_INPUT_SELECTOR}
    visible = {COMPOSER_SELECTOR}
    if with_preview:
        elements.add(PREVIEW_SELECTOR)
        visible.add(PREVIEW_SELECTOR)
    return FakePage(elements=elements, visible=visible, **kwargs)


def _fake_connected(context: FakeContext, page: FakePage):
    @contextlib.asynccontextmanager
    async def fake_connected(_: Session) -> AsyncIterator[tuple[Any, Any, Any]]:
        yield None, context, page

    return fake_connected


@pytest.fixture(autouse=True)
def _isolated_actions(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(x_platform, "PageActions", FakeActions)


def test_prepare_post_fills_text_and_media_without_publishing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def run() -> None:
        media = tmp_path / "photo.png"
        media.write_bytes(b"fake-image")
        page = _composer_page()
        context = FakeContext([page], [_logged_in_cookie()])
        calls: list[bool] = []

        async def ensure(headed: bool = False) -> Session:
            calls.append(headed)
            return _session()

        monkeypatch.setattr(posting, "ensure_browser", ensure)
        monkeypatch.setattr(posting, "connected", _fake_connected(context, page))

        result = await posting.prepare_post("x", "hello\nworld", [str(media)])
        assert calls == [False]
        assert result["prepared"] is True
        assert result["published"] is False
        assert result["dry_run"] is True
        assert result["mode"] == "dry_run"
        assert result["text_length"] == len("hello\nworld")
        assert result["media_count"] == 1
        assert result["composer_selector"] == COMPOSER_SELECTOR
        assert result["warning"] is None
        assert page.text == "hello\nworld"
        assert page.media_paths == [str(media.resolve())]

    asyncio.run(run())


def test_prepare_post_supports_legacy_contenteditable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        page = FakePage(
            url="https://x.com/home",
            elements={LEGACY_EDITOR_SELECTOR},
            visible={LEGACY_EDITOR_SELECTOR},
        )
        context = FakeContext([page], [_logged_in_cookie()])
        monkeypatch.setattr(posting, "ensure_browser", _ensure_session())
        monkeypatch.setattr(posting, "connected", _fake_connected(context, page))

        result = await posting.prepare_post("x", "legacy editor text")
        assert result["composer_selector"] == LEGACY_EDITOR_SELECTOR
        assert result["published"] is False
        assert result["mode"] == "dry_run"
        assert page.text == "legacy editor text"

    asyncio.run(run())


def test_prepare_post_refuses_to_overwrite_existing_draft(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        page = _composer_page(text="existing draft")
        context = FakeContext([page], [_logged_in_cookie()])
        monkeypatch.setattr(posting, "ensure_browser", _ensure_session())
        monkeypatch.setattr(posting, "connected", _fake_connected(context, page))
        with pytest.raises(SocialMcpError, match="已有未发送内容"):
            await posting.prepare_post("x", "new text")
        assert page.text == "existing draft"

    asyncio.run(run())


def test_prepare_post_requires_login(monkeypatch: pytest.MonkeyPatch) -> None:
    async def run() -> None:
        page = _composer_page()
        context = FakeContext([page], [])
        monkeypatch.setattr(posting, "ensure_browser", _ensure_session())
        monkeypatch.setattr(posting, "connected", _fake_connected(context, page))
        with pytest.raises(SocialMcpError, match="尚未登录"):
            await posting.prepare_post("x", "hello")

    asyncio.run(run())


def test_prepare_post_publishes_existing_draft_only_when_dry_run_false(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        page = _composer_page(text="prepared text")
        page.elements.add(POST_BUTTON_SELECTOR)
        page.visible.add(POST_BUTTON_SELECTOR)
        context = FakeContext([page], [_logged_in_cookie()])
        monkeypatch.setattr(posting, "current_session", lambda: _session())

        def fail(*_args: Any, **_kwargs: Any) -> None:
            raise AssertionError("已有草稿发布时不应重新启动浏览器")

        monkeypatch.setattr(posting, "ensure_browser", fail)
        monkeypatch.setattr(posting, "connected", _fake_connected(context, page))
        result = await posting.prepare_post("x", dry_run=False)
        assert result["prepared"] is False
        assert result["published"] is True
        assert result["dry_run"] is False
        assert result["mode"] == "published"
        assert page.published is True
        assert POST_BUTTON_SELECTOR in page.clicked

    asyncio.run(run())


def test_prepare_post_fills_and_publishes_when_explicit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        page = _composer_page()
        page.elements.add(POST_BUTTON_SELECTOR)
        page.visible.add(POST_BUTTON_SELECTOR)
        context = FakeContext([page], [_logged_in_cookie()])
        monkeypatch.setattr(posting, "ensure_browser", _ensure_session())
        monkeypatch.setattr(posting, "connected", _fake_connected(context, page))
        result = await posting.prepare_post("x", "publish me", dry_run=False)
        assert result["prepared"] is True
        assert result["published"] is True
        assert result["mode"] == "published"
        assert page.text == "publish me"
        assert page.published is True

    asyncio.run(run())


def test_prepare_post_refuses_to_publish_empty_editor(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        page = _composer_page(with_preview=False)
        page.elements.add(POST_BUTTON_SELECTOR)
        page.visible.add(POST_BUTTON_SELECTOR)
        context = FakeContext([page], [_logged_in_cookie()])
        monkeypatch.setattr(posting, "ensure_browser", _ensure_session())
        monkeypatch.setattr(posting, "current_session", lambda: _session())
        monkeypatch.setattr(posting, "connected", _fake_connected(context, page))
        with pytest.raises(SocialMcpError, match="发帖编辑器为空"):
            await posting.prepare_post("x", dry_run=False)
        assert page.published is False

    asyncio.run(run())


def test_prepare_post_requires_running_browser_to_publish_existing_draft(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        monkeypatch.setattr(posting, "current_session", lambda: None)

        def fail(*_args: Any, **_kwargs: Any) -> None:
            raise AssertionError("不应启动浏览器")

        monkeypatch.setattr(posting, "ensure_browser", fail)
        with pytest.raises(SocialMcpError, match="没有可发布的草稿"):
            await posting.prepare_post("x", dry_run=False)

    asyncio.run(run())


def test_prepare_post_validates_inputs_before_launching_browser(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def run() -> None:
        def fail(*_args: Any, **_kwargs: Any) -> None:
            raise AssertionError("不应启动浏览器")

        monkeypatch.setattr(posting, "ensure_browser", fail)
        with pytest.raises(SocialMcpError, match="内容为空"):
            await posting.prepare_post("x")
        with pytest.raises(SocialMcpError, match="尚未适配"):
            await posting.prepare_post("xiaohongshu", "hello")
        with pytest.raises(PlatformError):
            await posting.prepare_post("unknown", "hello")
        with pytest.raises(SocialMcpError, match="媒体文件不存在"):
            await posting.prepare_post("x", "", [str(tmp_path / "missing.png")])
        with pytest.raises(SocialMcpError, match="最多 4 个"):
            await posting.prepare_post("x", "hello", [str(tmp_path / f"{i}.png") for i in range(5)])

    asyncio.run(run())
