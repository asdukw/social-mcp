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
