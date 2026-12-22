"""基于 myuri 的类人页面交互封装。

仅在真正操作浏览器时懒加载 myuri；底层 Playwright Page 必须为 async API。
"""

from __future__ import annotations

import asyncio
import contextlib
import random
from typing import Any


class PageActions:
    """把 myuri Cursor 绑定到一个 async Playwright Page。"""

    def __init__(self, page: Any) -> None:
        from myuri import create_cursor, from_playwright

        self._page = page
        self._driver = from_playwright(page)
        # 禁用自动错字：发帖与导出需要最终内容与输入完全一致
        self._cursor = create_cursor(
            self._driver,
            settings={"typing": {"mistake_multiplier": 0}},
        )
        self._disposed = False

    async def __aenter__(self) -> PageActions:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.dispose()

    async def click(self, selector: str) -> None:
        await self._cursor.click(selector)

    async def click_locator(self, locator: Any) -> None:
        """对无法用简单 CSS selector 稳定定位的按钮，按元素框用 myuri 轨迹点击。"""
        from myuri import BoundingBox, Vector, make_rng, plan_point

        box = None
        try:
            await locator.scroll_into_view_if_needed()
            box = await locator.bounding_box()
        except Exception:
            box = None
        if not box:
            await locator.click()
            return
        point = plan_point(
            BoundingBox(
                float(box["x"]),
                float(box["y"]),
                float(box["width"]),
                float(box["height"]),
            ),
            make_rng(random.getrandbits(32)),
        )
        await self._cursor.move_to(Vector(point.x, point.y))
        await self._cursor.click(None)

    async def paste(self, selector: str, text: str) -> None:
        await self._cursor.paste(text, selector)

    async def type(self, selector: str, text: str) -> None:
        await self._cursor.type(text, selector)

    async def press(self, key: str) -> None:
        await self._driver.press(key)

    async def scroll_page(self, distance: int = 1400) -> None:
        """用 myuri 的滚轮模型分段滚动页面并等待，之后再留出阅读停顿。"""
        from myuri import make_rng, plan_wheel

        steps = plan_wheel(
            0,
            distance,
            make_rng(random.getrandbits(32)),
            settings={"scroll": {"device": "mouse"}},
        )
        loop = asyncio.get_running_loop()
        start = loop.time()
        pending: list[asyncio.Task[Any]] = []
        for step in steps:
            if step[0] != "wheel":
                continue
            _, dx, dy, at = step
            wait = start + at / 1000.0 - loop.time()
            if wait > 0:
                await asyncio.sleep(wait)
            pending.append(asyncio.create_task(self._driver.wheel(dx, dy)))
        if pending:
            results = await asyncio.gather(*pending, return_exceptions=True)
            for result in results:
                if isinstance(result, BaseException):
                    raise result
        await asyncio.sleep(random.uniform(0.5, 1.0))

    async def dispose(self) -> None:
        if self._disposed:
            return
        self._disposed = True
        await self._cursor.dispose()


async def pause(page: Any, low_ms: int = 300, high_ms: int = 900) -> None:
    """在页面内等待随机时长；页面已关闭时静默忽略。"""
    low = max(0, min(int(low_ms), int(high_ms)))
    high = max(low, int(high_ms))
    with contextlib.suppress(Exception):
        await page.wait_for_timeout(random.randint(low, high))


__all__ = ["PageActions", "pause"]
