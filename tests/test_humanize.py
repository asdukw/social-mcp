"""类人操作与风控诊断的离线测试。"""

from __future__ import annotations

import random
from types import SimpleNamespace
from typing import Any

import pytest

from social_mcp.browser import humanize
from social_mcp.errors import SocialMcpError
from social_mcp.platforms import get_platform
from social_mcp.platforms.base import blocked_reason


class FakeMouse:
    def __init__(self) -> None:
        self.moves: list[tuple[float, float, int]] = []
        self.clicks: list[tuple[float, float]] = []
        self.wheels: list[float] = []

    def move(self, x: float, y: float, steps: int = 1) -> None:
        self.moves.append((x, y, steps))

    def click(self, x: float, y: float) -> None:
        self.clicks.append((x, y))

    def wheel(self, _delta_x: float, delta_y: float) -> None:
        self.wheels.append(delta_y)


class FakePage:
    def __init__(self) -> None:
        self.mouse = FakeMouse()
        self.waits: list[int] = []

    def wait_for_timeout(self, milliseconds: int) -> None:
        self.waits.append(milliseconds)


class FakeLocator:
    def __init__(self, box: dict[str, float] | None = None) -> None:
        self.box = box
        self.clicked = 0

    @property
    def first(self) -> FakeLocator:
        return self

    def bounding_box(self) -> dict[str, float] | None:
        return self.box

    def click(self) -> None:
        self.clicked += 1


class ChallengeLocator:
    def __init__(self, visible: bool) -> None:
        self.visible = visible

    @property
    def first(self) -> ChallengeLocator:
        return self

    def count(self) -> int:
        return 1 if self.visible else 0

    def is_visible(self) -> bool:
        return self.visible


class ChallengePage:
    def __init__(self, visible: bool) -> None:
        self.visible = visible
        self.selectors: list[str] = []

    def locator(self, selector: str) -> ChallengeLocator:
        self.selectors.append(selector)
        return ChallengeLocator(self.visible and 'iframe[src*="arkose"]' in selector)


def test_pause_stays_within_bounds() -> None:
    page = FakePage()
    humanize.pause(page, 200, 400, rng=random.Random(1))
    assert len(page.waits) == 1
    assert 200 <= page.waits[0] <= 400


def test_human_scroll_splits_distance_and_pauses() -> None:
    page = FakePage()
    humanize.human_scroll(page, direction=-1, distance=1000, steps=4, rng=random.Random(7))
    assert len(page.mouse.wheels) >= 4
    assert page.mouse.wheels[0] < 0
    assert sum(-delta for delta in page.mouse.wheels if delta < 0) >= 1000
    assert len(page.waits) >= 4
    assert all(0 < wait <= 1000 for wait in page.waits)


def test_human_click_moves_mouse_then_clicks_inside_box() -> None:
    page = FakePage()
    locator = FakeLocator({"x": 100, "y": 50, "width": 80, "height": 40})
    humanize.human_click(page, locator, rng=random.Random(3))
    assert locator.clicked == 0
    assert len(page.mouse.moves) >= 2
    assert len(page.mouse.clicks) == 1
    x, y = page.mouse.clicks[0]
    assert 100 <= x <= 180
    assert 50 <= y <= 90
    assert page.mouse.moves[-1][:2] == (x, y)


def test_human_click_falls_back_without_bounding_box() -> None:
    page = FakePage()
    locator = FakeLocator(None)
    humanize.human_click(page, locator, rng=random.Random(3))
    assert locator.clicked == 1
    assert page.mouse.clicks == []


def test_blocked_reason_detects_status_and_challenge() -> None:
    clear = ChallengePage(False)
    assert blocked_reason(clear, SimpleNamespace(status=403)) == "HTTP 403"
    assert blocked_reason(clear, SimpleNamespace(status=429)) == "HTTP 429"
    assert blocked_reason(clear, SimpleNamespace(status=200)) is None
    assert blocked_reason(ChallengePage(True), None) == "页面出现人机验证或风控挑战"


def test_raise_if_blocked_reports_without_retry() -> None:
    adapter = get_platform("x")
    with pytest.raises(SocialMcpError, match="风控拦截"):
        adapter.raise_if_blocked(ChallengePage(False), SimpleNamespace(status=429), "搜索")


def test_pause_works_without_page_wait_api() -> None:
    humanize.pause(SimpleNamespace(), 0, 0, rng=random.Random(1))


def test_human_scroll_without_mouse_api_does_not_fail() -> None:
    page: Any = SimpleNamespace(waits=[])

    def wait_for_timeout(milliseconds: int) -> None:
        page.waits.append(milliseconds)

    page.wait_for_timeout = wait_for_timeout
    humanize.human_scroll(page, distance=400, steps=2, rng=random.Random(2))
    assert len(page.waits) >= 2
