"""真实本机 Chromium 集成测试：启动、CDP 接入与 profile 登录态持久化。

默认跳过；显式运行：
    SOCIAL_MCP_INTEGRATION=1 uv run pytest -m browser
"""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

from social_mcp.browser import launcher
from social_mcp.services import auth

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

    from playwright.sync_api import sync_playwright

    browser = launcher.detect_browser()
    if browser is None:
        pytest.skip("本机未安装 Chrome / Edge / Chromium")
    assert launcher.current_session() is None

    session = launcher.ensure_browser(headed=False)
    assert launcher.current_session() is not None
    assert session.browser.profile_dir.is_dir()

    with sync_playwright() as playwright:
        _, context, _ = launcher.connect(playwright, session)
        context.add_cookies(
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
        assert any(cookie.get("name") == "web_session" for cookie in context.cookies())

    # 断开 Playwright 客户端后，分离的浏览器进程仍在运行
    assert launcher.current_session() is not None
    assert launcher.stop_browser() is True
    assert launcher.current_session() is None

    # 重新启动同一个 profile，登录 cookie 仍然存在
    session2 = launcher.ensure_browser(headed=False)
    try:
        with sync_playwright() as playwright:
            _, context, _ = launcher.connect(playwright, session2)
            cookies = context.cookies()
        assert any(
            cookie.get("name") == "web_session" and cookie.get("value") == "integration-cookie"
            for cookie in cookies
        )
    finally:
        launcher.stop_browser()

    # 仅有 web_session 不能判定小红书已登录（游客态也会收到该 cookie）
    result = auth.check_login("xiaohongshu")
    assert result["logged_in"] is False
    assert result["checked_with"] == "temporary_headless"


def test_x_composer_fill_works_in_real_chromium(isolated_home: Path) -> None:
    if os.environ.get("SOCIAL_MCP_INTEGRATION") != "1":
        pytest.skip("设置 SOCIAL_MCP_INTEGRATION=1 后运行真实浏览器集成测试")

    from playwright.sync_api import sync_playwright

    from social_mcp.platforms import x as x_platform

    if launcher.detect_browser() is None:
        pytest.skip("本机未安装 Chrome / Edge / Chromium")

    session = launcher.ensure_browser(headed=False)
    try:
        with sync_playwright() as playwright:
            _, _, page = launcher.connect(playwright, session)
            page.set_content(
                '<div role="dialog"><textarea aria-label="What is happening?"></textarea></div>'
            )
            textarea = page.locator('[role="dialog"] textarea').first
            x_platform._fill_composer(page, textarea, "textarea", "hello\nworld")
            assert textarea.input_value() == "hello\nworld"

            page.set_content(
                '<div data-testid="tweetTextarea_0" contenteditable="true" role="textbox"></div>'
            )
            editor = page.locator('[data-testid="tweetTextarea_0"]').first
            x_platform._fill_composer(page, editor, "contenteditable", "legacy\ntext")
            actual = editor.inner_text().strip().replace("\r\n", "\n")
            assert actual == "legacy\ntext"

            page.set_content(
                '<div role="dialog">'
                '<textarea aria-label="What is happening?">prepared text</textarea>'
                '<button type="button" '
                "onclick=\"this.closest('[role=dialog]').remove()\">Post</button>"
                "</div>"
            )
            x_platform.XAdapter().publish_draft(page)
            assert page.locator('[role="dialog"]').count() == 0
    finally:
        launcher.stop_browser()


def test_search_extractors_on_local_dom(isolated_home: Path) -> None:
    if os.environ.get("SOCIAL_MCP_INTEGRATION") != "1":
        pytest.skip("设置 SOCIAL_MCP_INTEGRATION=1 后运行真实浏览器集成测试")

    from playwright.sync_api import sync_playwright

    from social_mcp.platforms import x as x_platform
    from social_mcp.platforms import xiaohongshu as xhs_platform

    if launcher.detect_browser() is None:
        pytest.skip("本机未安装 Chrome / Edge / Chromium")

    session = launcher.ensure_browser(headed=False)
    try:
        with sync_playwright() as playwright:
            _, _, page = launcher.connect(playwright, session)
            page.set_content(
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
            x_posts = x_platform._extract_search_posts(page)
            assert len(x_posts) == 2
            assert x_posts[0].post_id == "111"
            assert x_posts[0].url == "https://x.com/alice/status/111"
            assert x_posts[0].author == "Alice"
            assert x_posts[0].text == "Hello world"
            assert x_posts[0].published_at == "2026-12-20T01:02:03Z"
            assert x_posts[0].metrics == {"reply": "3 replies", "like": "12 likes"}
            assert x_posts[0].media == ["https://example.com/a.jpg"]

            page.set_content(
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
            xhs_posts = xhs_platform._extract_search_posts(page)
            assert len(xhs_posts) == 1
            assert xhs_posts[0].post_id == "abc123"
            assert xhs_posts[0].url.startswith("https://www.xiaohongshu.com/explore/abc123")
            assert xhs_posts[0].title == "咖啡测评"
            assert xhs_posts[0].author == "小明"
            assert xhs_posts[0].published_at == "昨天"
            assert xhs_posts[0].metrics == {"likes": "1234"}
            assert xhs_posts[0].media == ["https://example.com/cover.jpg"]

            page.set_content("<div id='app'></div>")
            page.evaluate(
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
            state_posts = xhs_platform._extract_search_posts(page)
            assert len(state_posts) == 1
            assert state_posts[0].post_id == "a1b2c3"
            assert "xsec_token=state-token" in state_posts[0].url
            assert state_posts[0].title == "状态标题"
            assert state_posts[0].author == "状态作者"
            assert state_posts[0].metrics["likes"] == "99"
    finally:
        launcher.stop_browser()
