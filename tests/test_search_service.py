"""搜索服务与 Markdown 导出测试。"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from social_mcp.browser.launcher import Browser, Session
from social_mcp.errors import RiskControlError, SocialMcpError
from social_mcp.models import PostRecord
from social_mcp.services import search


class FakePage:
    def __init__(self, url: str = "about:blank") -> None:
        self.url = url
        self.closed = False

    async def close(self) -> None:
        self.closed = True


class FakeContext:
    def __init__(self) -> None:
        self.pages: list[FakePage] = []
        self.ensure_calls: list[bool] = []

    async def new_page(self) -> FakePage:
        page = FakePage()
        self.pages.append(page)
        return page


class FakeAdapter:
    id = "x"
    label = "X（Twitter）"
    platform = type("P", (), {"description": "test"})()

    def __init__(
        self,
        posts: list[PostRecord],
        *,
        logged_in: bool = True,
        error: Exception | None = None,
    ) -> None:
        self.posts = posts
        self.logged_in = logged_in
        self.error = error
        self.search_calls: list[tuple[str, int]] = []

    async def check_login(self, context: Any, page: Any | None = None) -> bool:
        return self.logged_in

    async def search(self, page: Any, query: str, limit: int) -> list[PostRecord]:
        self.search_calls.append((query, limit))
        if self.error is not None:
            raise self.error
        return self.posts[:limit]


def _session() -> Session:
    return Session(Browser("chrome", Path("C:/fake/chrome.exe")), 9222, "ws://fake", True)


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SOCIAL_MCP_HOME", str(tmp_path))
    monkeypatch.setenv("SOCIAL_MCP_SEARCH_MIN_INTERVAL", "0")
    monkeypatch.setenv("SOCIAL_MCP_SEARCH_HOURLY_LIMIT", "100")
    monkeypatch.setenv("SOCIAL_MCP_SEARCH_DAILY_LIMIT", "100")


def _run_search(
    monkeypatch: pytest.MonkeyPatch,
    adapter: FakeAdapter,
    *,
    query: str = "咖啡",
    limit: int = 10,
    output_path: str | None = None,
) -> tuple[dict[str, Any], FakeContext]:
    async def run() -> tuple[dict[str, Any], FakeContext]:
        context = FakeContext()
        monkeypatch.setattr(search, "get_platform", lambda _: adapter)

        async def fake_ensure_browser(headed: bool = True) -> Session:
            context.ensure_calls.append(headed)
            return _session()

        monkeypatch.setattr(search, "ensure_browser", fake_ensure_browser)

        @contextlib.asynccontextmanager
        async def fake_connected(_: Session) -> AsyncIterator[tuple[Any, Any, Any]]:
            yield None, context, FakePage()

        monkeypatch.setattr(search, "connected", fake_connected)
        result = await search.search_posts("x", query, limit, output_path)
        return result, context

    return asyncio.run(run())


def test_search_posts_exports_structured_markdown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SOCIAL_MCP_HOME", str(tmp_path))
    posts = [
        PostRecord(
            platform="x",
            post_id="111",
            url="https://x.com/alice/status/111",
            author="Alice",
            title="Hello world",
            text="Hello world\nsecond line",
            published_at="2026-12-20T01:02:03Z",
            metrics={"like": "12 likes", "reply": "3 replies"},
            media=["https://example.com/a.jpg"],
        ),
        PostRecord(
            platform="x",
            post_id="222",
            url="https://x.com/bob/status/222",
            author="Bob",
            title="",
            text="Second post",
        ),
    ]
    adapter = FakeAdapter(posts)
    result, context = _run_search(monkeypatch, adapter, query="coffee tips", limit=2)
    assert result["platform"] == "x"
    assert result["query"] == "coffee tips"
    assert result["count"] == 2
    assert result["limit"] == 2
    assert len(result["posts"]) == 2
    assert result["posts"][0]["author"] == "Alice"
    assert result["posts"][0]["metrics"]["like"] == "12 likes"
    assert result["posts"][0]["text"] == "Hello world\nsecond line"
    assert context.pages[0].closed is False
    assert context.ensure_calls == [False]
    assert adapter.search_calls == [("coffee tips", 2)]

    markdown_path = Path(result["markdown_path"])
    assert markdown_path.parent == tmp_path / "exports"
    assert markdown_path.name.startswith("x-")
    assert markdown_path.name.endswith("-coffee-tips.md")
    markdown = markdown_path.read_text(encoding="utf-8")
    assert markdown.startswith("---\nplatform: x\n")
    assert 'query: "coffee tips"' in markdown
    assert "count: 2" in markdown
    assert "# X（Twitter）搜索：coffee tips" in markdown
    assert "## 1. Hello world" in markdown
    assert "- 作者：Alice" in markdown
    assert "- 链接：https://x.com/alice/status/111" in markdown
    assert "- 互动数据：like=12 likes；reply=3 replies" in markdown
    assert "- 媒体：https://example.com/a.jpg" in markdown
    assert "> second line" in markdown
    assert "## 2. Second post" in markdown


def test_search_posts_supports_custom_output_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SOCIAL_MCP_HOME", str(tmp_path))
    target = tmp_path / "out" / "custom.md"
    adapter = FakeAdapter([PostRecord(platform="x", url="https://x.com/a/status/1", text="hello")])
    result, _ = _run_search(monkeypatch, adapter, output_path=str(target))
    assert Path(result["markdown_path"]) == target.resolve()
    assert target.is_file()
    assert "> hello" in target.read_text(encoding="utf-8")


def test_search_posts_supports_existing_directory_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SOCIAL_MCP_HOME", str(tmp_path))
    out_dir = tmp_path / "results"
    out_dir.mkdir()
    adapter = FakeAdapter([PostRecord(platform="x", url="https://x.com/a/status/1")])
    result, _ = _run_search(monkeypatch, adapter, output_path=str(out_dir))
    path = Path(result["markdown_path"])
    assert path.parent == out_dir.resolve()
    assert path.suffix == ".md"


def test_search_posts_validates_query_and_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        def fail(*_args: Any, **_kwargs: Any) -> None:
            raise AssertionError("参数错误时不应启动浏览器")

        monkeypatch.setattr(search, "get_platform", lambda _: FakeAdapter([]))
        monkeypatch.setattr(search, "ensure_browser", fail)
        with pytest.raises(SocialMcpError, match="搜索关键词为空"):
            await search.search_posts("x", "   ")
        with pytest.raises(SocialMcpError, match="limit 必须是正整数"):
            await search.search_posts("x", "a", 0)
        with pytest.raises(SocialMcpError, match="limit 必须是正整数"):
            await search.search_posts("x", "a", True)  # type: ignore[arg-type]
        with pytest.raises(SocialMcpError, match="超过上限"):
            await search.search_posts("x", "a", search.MAX_SEARCH_LIMIT + 1)

    asyncio.run(run())


def test_search_posts_requires_login(monkeypatch: pytest.MonkeyPatch) -> None:
    adapter = FakeAdapter([], logged_in=False)
    with pytest.raises(SocialMcpError, match="尚未登录"):
        _run_search(monkeypatch, adapter)
    assert adapter.search_calls == []


def test_search_posts_closes_page_on_error(monkeypatch: pytest.MonkeyPatch) -> None:
    async def run() -> None:
        adapter = FakeAdapter([], error=SocialMcpError("boom"))
        context = FakeContext()
        monkeypatch.setattr(search, "get_platform", lambda _: adapter)

        async def fake_ensure_browser(headed: bool = True) -> Session:
            return _session()

        monkeypatch.setattr(search, "ensure_browser", fake_ensure_browser)

        @contextlib.asynccontextmanager
        async def fake_connected(_: Session) -> AsyncIterator[tuple[Any, Any, Any]]:
            yield None, context, FakePage()

        monkeypatch.setattr(search, "connected", fake_connected)
        with pytest.raises(SocialMcpError, match="boom"):
            await search.search_posts("x", "hello", 1)
        assert context.pages[0].closed is True

    asyncio.run(run())


def test_search_posts_reuses_cached_result_without_browser(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    adapter = FakeAdapter(
        [PostRecord(platform="x", post_id="1", url="https://x.com/a/status/1", text="hello")]
    )
    first, _ = _run_search(monkeypatch, adapter)
    assert first["cached"] is False

    async def fail(*_args: Any, **_kwargs: Any) -> None:
        raise AssertionError("命中缓存时不应启动浏览器")

    monkeypatch.setattr(search, "ensure_browser", fail)
    second = asyncio.run(search.search_posts("x", "咖啡", 10))
    assert second["cached"] is True
    assert second["count"] == 1
    assert adapter.search_calls == [("咖啡", 10)]


def test_search_posts_enters_cooldown_after_risk_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    adapter = FakeAdapter([], error=RiskControlError("触发网络风控"))
    with pytest.raises(RiskControlError):
        _run_search(monkeypatch, adapter, query="第一")

    async def fail(*_args: Any, **_kwargs: Any) -> None:
        raise AssertionError("冷却期内不应启动浏览器")

    monkeypatch.setattr(search, "ensure_browser", fail)
    with pytest.raises(SocialMcpError, match="风控冷却"):
        asyncio.run(search.search_posts("x", "第二", 1))


def test_find_reusable_search_page_uses_adapter_predicate() -> None:
    class ReuseAdapter:
        def can_reuse_for_search(self, url: str) -> bool:
            return "/search_result" in url

    context = FakeContext()
    home = FakePage("https://www.xiaohongshu.com/explore")
    result_page = FakePage("https://www.xiaohongshu.com/search_result?keyword=x")
    context.pages = [home, result_page]
    found = search.find_reusable_search_page(context, ReuseAdapter())
    assert found is result_page
