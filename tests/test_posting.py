"""草稿式发帖服务的离线测试，使用假浏览器页面。"""

from __future__ import annotations

import contextlib
from pathlib import Path
from typing import Any

import pytest

from social_mcp.browser.launcher import Browser, Session
from social_mcp.errors import PlatformError, SocialMcpError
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

    def count(self) -> int:
        return 1 if self.selector in self.page.elements else 0

    def is_visible(self) -> bool:
        return self.selector in self.page.visible

    def click(self) -> None:
        self.page.clicked.append(self.selector)
        if self.selector == POST_BUTTON_SELECTOR:
            self.page.published = True

    def fill(self, value: str) -> None:
        self.page.text = value

    def input_value(self) -> str:
        return self.page.text

    def inner_text(self) -> str:
        if self.selector == POST_BUTTON_SELECTOR:
            return self.page.button_label
        return self.page.text

    def all(self) -> list[FakeLocator]:
        return [self] if self.count() > 0 else []

    def is_enabled(self) -> bool:
        return self.page.button_enabled

    def get_attribute(self, _: str) -> str | None:
        return None

    def wait_for(self, state: str, **_: Any) -> None:
        if state == "hidden" and self.page.published:
            return
        raise RuntimeError("not hidden")

    def set_input_files(self, paths: list[str]) -> None:
        self.page.media_paths = list(paths)


class FakeKeyboard:
    def __init__(self, page: FakePage) -> None:
        self.page = page

    def press(self, _: str) -> None:
        return None

    def insert_text(self, text: str) -> None:
        self.page.text = text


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
        self.keyboard = FakeKeyboard(self)

    def locator(self, selector: str) -> FakeLocator:
        return FakeLocator(self, selector)

    def goto(self, url: str, **_: Any) -> None:
        self.url = url

    def wait_for_timeout(self, _: int) -> None:
        return None

    def bring_to_front(self) -> None:
        self.front = True


class FakeContext:
    def __init__(self, pages: list[FakePage], cookies: list[dict[str, Any]] | None = None) -> None:
        self.pages = pages
        self._cookies = cookies or []

    def cookies(self) -> list[dict[str, Any]]:
        return list(self._cookies)

    def new_page(self) -> FakePage:
        page = FakePage()
        self.pages.append(page)
        return page


def _session() -> Session:
    return Session(Browser("chrome", Path("C:/fake/chrome.exe")), 9222, "ws://fake", True)


def _logged_in_cookie() -> dict[str, Any]:
    return {"name": "auth_token", "value": "abc", "domain": ".x.com", "expires": -1}


def _composer_page(*, with_preview: bool = True, **kwargs: Any) -> FakePage:
    elements = {COMPOSER_SELECTOR, MEDIA_INPUT_SELECTOR}
    visible = {COMPOSER_SELECTOR}
    if with_preview:
        elements.add(PREVIEW_SELECTOR)
        visible.add(PREVIEW_SELECTOR)
    return FakePage(elements=elements, visible=visible, **kwargs)


def test_prepare_post_fills_text_and_media_without_publishing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    media = tmp_path / "photo.png"
    media.write_bytes(b"fake-image")
    page = _composer_page()
    context = FakeContext([page], [_logged_in_cookie()])
    monkeypatch.setattr(posting, "ensure_browser", lambda headed=True: _session())

    @contextlib.contextmanager
    def fake_connected(_: Session):
        yield None, context, page

    monkeypatch.setattr(posting, "connected", fake_connected)

    result = posting.prepare_post("x", "hello\nworld", [str(media)])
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


def test_prepare_post_supports_legacy_contenteditable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    page = FakePage(
        url="https://x.com/home",
        elements={LEGACY_EDITOR_SELECTOR},
        visible={LEGACY_EDITOR_SELECTOR},
    )
    context = FakeContext([page], [_logged_in_cookie()])
    monkeypatch.setattr(posting, "ensure_browser", lambda headed=True: _session())

    @contextlib.contextmanager
    def fake_connected(_: Session):
        yield None, context, page

    monkeypatch.setattr(posting, "connected", fake_connected)
    result = posting.prepare_post("x", "legacy editor text")
    assert result["composer_selector"] == LEGACY_EDITOR_SELECTOR
    assert result["published"] is False
    assert result["mode"] == "dry_run"
    assert page.text == "legacy editor text"


def test_prepare_post_refuses_to_overwrite_existing_draft(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    page = _composer_page(text="existing draft")
    context = FakeContext([page], [_logged_in_cookie()])
    monkeypatch.setattr(posting, "ensure_browser", lambda headed=True: _session())

    @contextlib.contextmanager
    def fake_connected(_: Session):
        yield None, context, page

    monkeypatch.setattr(posting, "connected", fake_connected)
    with pytest.raises(SocialMcpError, match="已有未发送内容"):
        posting.prepare_post("x", "new text")
    assert page.text == "existing draft"


def test_prepare_post_requires_login(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    page = _composer_page()
    context = FakeContext([page], [])
    monkeypatch.setattr(posting, "ensure_browser", lambda headed=True: _session())

    @contextlib.contextmanager
    def fake_connected(_: Session):
        yield None, context, page

    monkeypatch.setattr(posting, "connected", fake_connected)
    with pytest.raises(SocialMcpError, match="尚未登录"):
        posting.prepare_post("x", "hello")


def test_prepare_post_publishes_existing_draft_only_when_dry_run_false(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    page = _composer_page(text="prepared text")
    page.elements.add(POST_BUTTON_SELECTOR)
    page.visible.add(POST_BUTTON_SELECTOR)
    context = FakeContext([page], [_logged_in_cookie()])
    monkeypatch.setattr(posting, "current_session", lambda: _session())

    def fail(*_args: Any, **_kwargs: Any) -> None:
        raise AssertionError("已有草稿发布时不应重新启动浏览器")

    monkeypatch.setattr(posting, "ensure_browser", fail)

    @contextlib.contextmanager
    def fake_connected(_: Session):
        yield None, context, page

    monkeypatch.setattr(posting, "connected", fake_connected)
    result = posting.prepare_post("x", dry_run=False)
    assert result["prepared"] is False
    assert result["published"] is True
    assert result["dry_run"] is False
    assert result["mode"] == "published"
    assert page.published is True
    assert POST_BUTTON_SELECTOR in page.clicked


def test_prepare_post_fills_and_publishes_when_explicit(monkeypatch: pytest.MonkeyPatch) -> None:
    page = _composer_page()
    page.elements.add(POST_BUTTON_SELECTOR)
    page.visible.add(POST_BUTTON_SELECTOR)
    context = FakeContext([page], [_logged_in_cookie()])
    monkeypatch.setattr(posting, "ensure_browser", lambda headed=True: _session())

    @contextlib.contextmanager
    def fake_connected(_: Session):
        yield None, context, page

    monkeypatch.setattr(posting, "connected", fake_connected)
    result = posting.prepare_post("x", "publish me", dry_run=False)
    assert result["prepared"] is True
    assert result["published"] is True
    assert result["mode"] == "published"
    assert page.text == "publish me"
    assert page.published is True


def test_prepare_post_refuses_to_publish_empty_editor(monkeypatch: pytest.MonkeyPatch) -> None:
    page = _composer_page(with_preview=False)
    page.elements.add(POST_BUTTON_SELECTOR)
    page.visible.add(POST_BUTTON_SELECTOR)
    context = FakeContext([page], [_logged_in_cookie()])
    monkeypatch.setattr(posting, "ensure_browser", lambda headed=True: _session())
    monkeypatch.setattr(posting, "current_session", lambda: _session())

    @contextlib.contextmanager
    def fake_connected(_: Session):
        yield None, context, page

    monkeypatch.setattr(posting, "connected", fake_connected)
    with pytest.raises(SocialMcpError, match="发帖编辑器为空"):
        posting.prepare_post("x", dry_run=False)
    assert page.published is False


def test_prepare_post_requires_running_browser_to_publish_existing_draft(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(posting, "current_session", lambda: None)

    def fail(*_args: Any, **_kwargs: Any) -> None:
        raise AssertionError("不应启动浏览器")

    monkeypatch.setattr(posting, "ensure_browser", fail)
    with pytest.raises(SocialMcpError, match="没有可发布的草稿"):
        posting.prepare_post("x", dry_run=False)


def test_prepare_post_validates_inputs_before_launching_browser(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(*_args: Any, **_kwargs: Any) -> None:
        raise AssertionError("不应启动浏览器")

    monkeypatch.setattr(posting, "ensure_browser", fail)
    with pytest.raises(SocialMcpError, match="内容为空"):
        posting.prepare_post("x")
    with pytest.raises(SocialMcpError, match="尚未适配"):
        posting.prepare_post("xiaohongshu", "hello")
    with pytest.raises(PlatformError):
        posting.prepare_post("unknown", "hello")
    with pytest.raises(SocialMcpError, match="媒体文件不存在"):
        posting.prepare_post("x", "", [str(tmp_path / "missing.png")])
    with pytest.raises(SocialMcpError, match="最多 4 个"):
        posting.prepare_post("x", "hello", [str(tmp_path / f"{i}.png") for i in range(5)])
