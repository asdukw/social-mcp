"""真实本机 Chromium 集成测试：启动、CDP 接入与 profile 登录态持久化。

默认跳过；显式运行：
    SOCIAL_MCP_INTEGRATION=1 uv run pytest -m browser
"""

from __future__ import annotations

import asyncio
import os
import time
from pathlib import Path

import pytest

from social_mcp.browser import launcher
from social_mcp.browser.actions import PageActions

pytestmark = pytest.mark.browser


@pytest.fixture
def isolated_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("SOCIAL_MCP_HOME", str(tmp_path))
    monkeypatch.delenv("SOCIAL_MCP_BROWSER_PATH", raising=False)
    monkeypatch.delenv("CHROME_EXECUTABLE_PATH", raising=False)
    return tmp_path


def test_profile_persists_login_cookie_across_browser_restart(isolated_home: Path) -> None:
    if os.environ.get("SOCIAL_MCP_INTEGRATION") != "1":
        pytest.skip("设置 SOCIAL_MCP_INTEGRATION=1 后运行真实浏览器集成测试")

    async def run() -> None:
        from playwright.async_api import async_playwright

        browser = launcher.detect_browser()
        if browser is None:
            pytest.skip("本机未安装 Chrome / Edge / Chromium")
        assert launcher.current_session() is None

        session = await launcher.ensure_browser(headed=False)
        assert launcher.current_session() is not None
        assert session.browser.profile_dir.is_dir()

        async with async_playwright() as playwright:
            _, context, _ = await launcher.connect(playwright, session)
            await context.add_cookies(
                [
                    {
                        "name": "web_session",
                        "value": "integration-cookie",
                        "domain": ".xiaohongshu.com",
                        "path": "/",
                        "expires": time.time() + 3600,
                    }
                ]
            )
            cookies = await context.cookies()
            assert any(cookie.get("name") == "web_session" for cookie in cookies)

        # 断开 Playwright 客户端后，分离的浏览器进程仍在运行
        assert launcher.current_session() is not None
        assert await launcher.stop_browser() is True
        assert launcher.current_session() is None

        # 重新启动同一个 profile，登录 cookie 仍然存在
        session2 = await launcher.ensure_browser(headed=False)
        try:
            async with async_playwright() as playwright:
                _, context, _ = await launcher.connect(playwright, session2)
                cookies = await context.cookies()
            assert any(
                cookie.get("name") == "web_session" and cookie.get("value") == "integration-cookie"
                for cookie in cookies
            )
        finally:
            await launcher.stop_browser()

    asyncio.run(run())


def test_x_composer_fill_works_in_real_chromium(isolated_home: Path) -> None:
    if os.environ.get("SOCIAL_MCP_INTEGRATION") != "1":
        pytest.skip("设置 SOCIAL_MCP_INTEGRATION=1 后运行真实浏览器集成测试")

    async def run() -> None:
        from playwright.async_api import async_playwright

        from social_mcp.platforms import x as x_platform

        if launcher.detect_browser() is None:
            pytest.skip("本机未安装 Chrome / Edge / Chromium")

        session = await launcher.ensure_browser(headed=False)
        try:
            async with async_playwright() as playwright:
                _, _, page = await launcher.connect(playwright, session)
                await page.set_content(
                    '<div role="dialog"><textarea aria-label="What is happening?"></textarea></div>'
                )
                textarea = page.locator('[role="dialog"] textarea').first
                async with PageActions(page) as actions:
                    await x_platform._fill_composer(
                        page,
                        textarea,
                        "textarea",
                        '[role="dialog"] textarea',
                        "hello\nworld",
                        actions,
                    )
                assert await textarea.input_value() == "hello\nworld"

                await page.set_content(
                    '<div data-testid="tweetTextarea_0" contenteditable="true" role="textbox"></div>'
                )
                editor = page.locator('[data-testid="tweetTextarea_0"]').first
                async with PageActions(page) as actions:
                    await x_platform._fill_composer(
                        page,
                        editor,
                        "contenteditable",
                        '[data-testid="tweetTextarea_0"]',
                        "legacy\ntext",
                        actions,
                    )
                actual = (await editor.inner_text()).strip().replace("\r\n", "\n")
                assert actual == "legacy\ntext"

                await page.set_content(
                    '<div role="dialog">'
                    '<textarea aria-label="What is happening?">prepared text</textarea>'
                    '<button type="button" '
                    "onclick=\"this.closest('[role=dialog]').remove()\">Post</button>"
                    "</div>"
                )
                await x_platform.XAdapter().publish_draft(page)
                assert await page.locator('[role="dialog"]').count() == 0
        finally:
            await launcher.stop_browser()

    asyncio.run(run())


def test_page_actions_scroll_page_in_real_chromium(isolated_home: Path) -> None:
    if os.environ.get("SOCIAL_MCP_INTEGRATION") != "1":
        pytest.skip("设置 SOCIAL_MCP_INTEGRATION=1 后运行真实浏览器集成测试")

    async def run() -> None:
        from playwright.async_api import async_playwright

        if launcher.detect_browser() is None:
            pytest.skip("本机未安装 Chrome / Edge / Chromium")

        session = await launcher.ensure_browser(headed=False)
        try:
            async with async_playwright() as playwright:
                _, _, page = await launcher.connect(playwright, session)
                await page.set_content('<div style="height: 5000px">tall page</div>')
                async with PageActions(page) as actions:
                    await actions.scroll_page(distance=600)
                offset = await page.evaluate("() => window.scrollY")
                assert offset > 0
        finally:
            await launcher.stop_browser()

    asyncio.run(run())


def test_search_extractors_on_local_dom(isolated_home: Path) -> None:
    if os.environ.get("SOCIAL_MCP_INTEGRATION") != "1":
        pytest.skip("设置 SOCIAL_MCP_INTEGRATION=1 后运行真实浏览器集成测试")

    async def run() -> None:
        from playwright.async_api import async_playwright

        from social_mcp.platforms import maimai as maimai_platform
        from social_mcp.platforms import x as x_platform
        from social_mcp.platforms import xiaohongshu as xhs_platform

        if launcher.detect_browser() is None:
            pytest.skip("本机未安装 Chrome / Edge / Chromium")

        session = await launcher.ensure_browser(headed=False)
        try:
            async with async_playwright() as playwright:
                _, _, page = await launcher.connect(playwright, session)
                await page.set_content(
                    '<article data-testid="tweet">'
                    '<a href="https://x.com/alice/status/111"><time datetime="2026-12-20T01:02:03Z">2h</time></a>'
                    '<div data-testid="User-Name">Alice<br><span>@alice</span></div>'
                    '<div data-testid="tweetText">Hello <b>world</b></div>'
                    '<button data-testid="reply" aria-label="3 replies">3</button>'
                    '<button data-testid="like" aria-label="12 likes">12</button>'
                    '<div data-testid="tweetPhoto"><img src="https://example.com/a.jpg"></div>'
                    "</article>"
                    '<article data-testid="tweet">'
                    '<a href="https://x.com/bob/status/222"></a>'
                    '<div data-testid="tweetText">Second post</div>'
                    "</article>"
                )
                x_posts = await x_platform._extract_search_posts(page)
                assert len(x_posts) == 2
                assert x_posts[0].post_id == "111"
                assert x_posts[0].url == "https://x.com/alice/status/111"
                assert x_posts[0].author == "Alice"
                assert x_posts[0].text == "Hello world"
                assert x_posts[0].published_at == "2026-12-20T01:02:03Z"
                assert x_posts[0].metrics == {"reply": "3 replies", "like": "12 likes"}
                assert x_posts[0].media == ["https://example.com/a.jpg"]

                await page.set_content(
                    '<section class="note-item">'
                    '<a class="cover" href="https://www.xiaohongshu.com/explore/abc123?xsec_token=tok">'
                    '<img src="https://example.com/cover.jpg"></a>'
                    '<div class="title"><span>咖啡测评</span></div>'
                    '<div class="author"><span class="name">小明</span>'
                    '<span class="time">昨天</span></div>'
                    '<div class="like-wrapper"><span class="count">1234</span></div>'
                    "</section>"
                    '<section class="query-note-item">'
                    '<a href="https://www.xiaohongshu.com/explore/deadbeef">相关搜索</a>'
                    "</section>"
                )
                xhs_posts = await xhs_platform._extract_search_posts(page)
                assert len(xhs_posts) == 1
                assert xhs_posts[0].post_id == "abc123"
                assert xhs_posts[0].url.startswith("https://www.xiaohongshu.com/explore/abc123")
                assert xhs_posts[0].title == "咖啡测评"
                assert xhs_posts[0].author == "小明"
                assert xhs_posts[0].published_at == "昨天"
                assert xhs_posts[0].metrics == {"likes": "1234"}
                assert xhs_posts[0].media == ["https://example.com/cover.jpg"]

                await page.set_content("<div id='app'></div>")
                await page.evaluate(
                    """() => {
                      window.__INITIAL_STATE__ = {
                        search: {
                          feeds: {
                            value: [{
                              id: 'a1b2c3',
                              xsecToken: 'state-token',
                              noteCard: {
                                displayTitle: '状态标题',
                                user: { nickname: '状态作者' },
                                interactInfo: {
                                  likedCount: '99',
                                  collectedCount: '8',
                                  commentCount: '7'
                                },
                                cover: { urlDefault: 'https://example.com/state.jpg' }
                              }
                            }]
                          }
                        }
                      };
                    }"""
                )
                state_posts = await xhs_platform._extract_search_posts(page)
                assert len(state_posts) == 1
                assert state_posts[0].post_id == "a1b2c3"
                assert "xsec_token=state-token" in state_posts[0].url
                assert state_posts[0].title == "状态标题"
                assert state_posts[0].author == "状态作者"
                assert state_posts[0].metrics["likes"] == "99"

                await page.set_content(
                    '<ul class="list-group">'
                    '<li class="list-group-item">'
                    '<div class="media-body"><span class="font-15 cursor-pointer">陈韡</span></div>'
                    '<div class="font-15 m-t-5"><p>分享一个 <mark>AI</mark> offer 选择</p></div>'
                    '<p class="clearfix"><span class="pull-right text-muted small">'
                    "1 赞 1 分享 10 评论</span></p>"
                    "</li>"
                    "</ul>"
                )
                await page.evaluate(
                    """() => {
                      const li = document.querySelector('.list-group-item');
                      li['__reactInternalInstance$test'] = {
                        memoizedProps: {
                          feed: { fid: '1936715389', efid: 'tok', feed: { id: '1936715389' } }
                        },
                        return: null
                      };
                    }"""
                )
                maimai_posts = await maimai_platform._extract_search_posts(page)
                assert len(maimai_posts) == 1
                assert maimai_posts[0].post_id == "1936715389"
                assert maimai_posts[0].url.endswith("fid=1936715389&efid=tok")
                assert maimai_posts[0].author == "陈韡"
                assert maimai_posts[0].text == "分享一个 AI offer 选择"
                assert maimai_posts[0].metrics == {"likes": "1", "shares": "1", "comments": "10"}
        finally:
            await launcher.stop_browser()

    asyncio.run(run())
