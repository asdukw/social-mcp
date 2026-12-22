"""myuri 交互封装与风控诊断的离线测试。"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest

from social_mcp.browser import actions as actions_module
from social_mcp.errors import SocialMcpError
from social_mcp.platforms import get_platform
from social_mcp.platforms.base import blocked_reason
from social_mcp.platforms.xiaohongshu import XiaohongshuAdapter


class FakeMouse:
    def __init__(self) -> None:
        self.wheels: list[tuple[float, float]] = []

    async def wheel(self, delta_x: float, delta_y: float) -> None:
        self.wheels.append((delta_x, delta_y))


class FakePage:
    def __init__(self) -> None:
        self.mouse = FakeMouse()
        self.waits: list[int] = []

    async def wait_for_timeout(self, milliseconds: int) -> None:
        self.waits.append(milliseconds)


class ChallengeLocator:
    def __init__(self, visible: bool) -> None:
        self.visible = visible

    @property
    def first(self) -> ChallengeLocator:
        return self

    async def count(self) -> int:
        return 1 if self.visible else 0

    async def is_visible(self) -> bool:
        return self.visible


class ChallengePage:
    def __init__(self, visible: bool) -> None:
        self.visible = visible

    def locator(self, selector: str) -> ChallengeLocator:
        return ChallengeLocator(self.visible and 'iframe[src*="arkose"]' in selector)


def test_blocked_reason_detects_status_and_challenge() -> None:
    async def run() -> None:
        clear = ChallengePage(False)
        assert await blocked_reason(clear, SimpleNamespace(status=403)) == "HTTP 403"
        assert await blocked_reason(clear, SimpleNamespace(status=429)) == "HTTP 429"
        assert await blocked_reason(clear, SimpleNamespace(status=200)) is None
        assert await blocked_reason(ChallengePage(True), None) == "页面出现人机验证或风控挑战"

    asyncio.run(run())


def test_raise_if_blocked_reports_without_retry() -> None:
    async def run() -> None:
        adapter = get_platform("x")
        with pytest.raises(SocialMcpError, match="风控拦截"):
            await adapter.raise_if_blocked(
                ChallengePage(False), SimpleNamespace(status=429), "搜索"
            )

    asyncio.run(run())


def test_pause_stays_within_bounds() -> None:
    async def run() -> None:
        page = FakePage()
        await actions_module.pause(page, 200, 400)
        assert len(page.waits) == 1
        assert 200 <= page.waits[0] <= 400

    asyncio.run(run())


def test_scroll_plan_runs_through_myuri_driver() -> None:
    async def run() -> None:
        from social_mcp.browser.actions import PageActions

        actions: Any = object.__new__(PageActions)
        actions._disposed = False
        driver = FakeMouse()

        class DriverProxy:
            async def wheel(self, dx: float, dy: float) -> None:
                await driver.wheel(dx, dy)

        actions._driver = DriverProxy()
        await PageActions.scroll_page(actions, distance=600)
        assert driver.wheels
        assert sum(dy for _, dy in driver.wheels) > 0

    asyncio.run(run())


def test_pause_works_without_wait_api() -> None:
    async def run() -> None:
        await actions_module.pause(SimpleNamespace(), 0, 0)

    asyncio.run(run())


def test_myuri_cursor_plan_is_deterministic() -> None:
    from myuri import BoundingBox, make_rng, plan_point

    box = BoundingBox(10, 20, 100, 40)
    first = plan_point(box, make_rng(42))
    second = plan_point(box, make_rng(42))
    assert first == second
    assert 10 <= first.x <= 110
    assert 20 <= first.y <= 60


def test_xhs_network_risk_page_is_reported_clearly() -> None:
    adapter = XiaohongshuAdapter()
    url = (
        "https://www.xiaohongshu.com/website-login/error"
        "?error_code=300012&error_msg=%E5%BD%93%E5%89%8D%E7%BD%91%E7%BB%9C"
        "%E5%AD%98%E5%9C%A8%E9%A3%8E%E9%99%A9"
    )
    with pytest.raises(SocialMcpError, match="网络风控"):
        adapter._raise_if_network_risk(url)
    adapter._raise_if_network_risk("https://www.xiaohongshu.com/explore")
