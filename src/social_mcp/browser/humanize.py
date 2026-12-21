"""类人操作辅助：随机停顿、分段滚动与带轨迹点击。

用于降低固定节奏特征；不修改浏览器指纹，不绕过平台风控或验证码。
在测试用的假页面或缺少鼠标接口的页面上会退化为最小操作。
"""

from __future__ import annotations

import contextlib
import random
import time
from typing import Any

_DEFAULT_RNG = random.Random()


def _sleep(page: Any, milliseconds: int) -> None:
    delay_ms = max(0, int(milliseconds))
    if delay_ms == 0:
        return
    wait = getattr(page, "wait_for_timeout", None)
    if callable(wait):
        with contextlib.suppress(Exception):
            wait(delay_ms)
        return
    time.sleep(delay_ms / 1000)


def pause(
    page: Any,
    low_ms: int = 400,
    high_ms: int = 1100,
    *,
    rng: random.Random | None = None,
) -> None:
    """在区间内随机等待，避免完全固定的节拍。"""
    generator = rng or _DEFAULT_RNG
    low = max(0, min(int(low_ms), int(high_ms)))
    high = max(low, int(high_ms))
    _sleep(page, int(generator.uniform(low, high)))


def human_scroll(
    page: Any,
    *,
    direction: int = 1,
    distance: int = 1400,
    steps: int | None = None,
    rng: random.Random | None = None,
) -> None:
    """分多段滚动并加入随机停顿与偶发回滚修正。"""
    generator = rng or _DEFAULT_RNG
    total = max(120, int(distance))
    count = max(1, steps if steps is not None else generator.randint(3, 5))
    weights = [generator.uniform(0.7, 1.3) for _ in range(count)]
    scale = total / sum(weights)
    deltas = [max(1, int(weight * scale)) for weight in weights]
    deltas[-1] = max(1, deltas[-1] + total - sum(deltas))
    sign = -1 if direction < 0 else 1
    mouse = getattr(page, "mouse", None)

    for index, delta in enumerate(deltas):
        if mouse is not None:
            try:
                mouse.wheel(0, sign * delta)
            except Exception:
                return
        pause(page, 260, 620, rng=generator)
        if index < len(deltas) - 1 and generator.random() < 0.2:
            if mouse is not None:
                with contextlib.suppress(Exception):
                    mouse.wheel(0, -sign * generator.randint(60, 180))
            pause(page, 220, 520, rng=generator)
    pause(page, 500, 1000, rng=generator)


def _safe_bounding_box(locator: Any) -> dict[str, float] | None:
    bounding_box = getattr(locator, "bounding_box", None)
    if not callable(bounding_box):
        return None
    try:
        raw = bounding_box()
    except Exception:
        return None
    if not isinstance(raw, dict):
        return None
    values: dict[str, float] = {}
    for key in ("x", "y", "width", "height"):
        value = raw.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        values[key] = float(value)
    if values["width"] <= 0 or values["height"] <= 0:
        return None
    return values


def human_click(
    page: Any,
    locator: Any,
    *,
    hover_low_ms: int = 120,
    hover_high_ms: int = 360,
    rng: random.Random | None = None,
) -> None:
    """先移动到元素附近再落到元素内随机位置点击；无法获取坐标时直接点击。"""
    generator = rng or _DEFAULT_RNG
    mouse = getattr(page, "mouse", None)
    box = _safe_bounding_box(locator)
    if mouse is None or box is None:
        locator.click()
        return

    x = box["x"] + box["width"] * generator.uniform(0.25, 0.75)
    y = box["y"] + box["height"] * generator.uniform(0.25, 0.75)
    approach_x = max(10.0, box["x"] - generator.uniform(30.0, 110.0))
    approach_y = max(10.0, box["y"] - generator.uniform(20.0, 80.0))
    try:
        mouse.move(approach_x, approach_y, steps=generator.randint(4, 8))
        pause(page, 80, 180, rng=generator)
        mouse.move(
            x + generator.uniform(-6.0, 6.0),
            y + generator.uniform(-6.0, 6.0),
            steps=generator.randint(8, 16),
        )
        pause(page, hover_low_ms, hover_high_ms, rng=generator)
        mouse.move(x, y, steps=generator.randint(2, 4))
        mouse.click(x, y)
    except Exception:
        locator.click()


__all__ = ["human_click", "human_scroll", "pause"]
