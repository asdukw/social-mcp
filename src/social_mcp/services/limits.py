"""搜索限流、风控冷却与同关键词结果缓存。"""

from __future__ import annotations

import json
import math
import os
import time
from typing import Any

from .. import config
from ..errors import SocialMcpError
from ..models import PostRecord

_HOUR = 3600.0
_DAY = 86400.0
_MAX_CACHE_ENTRIES = 30


def _env_number(name: str, default: float, *, minimum: float = 0.0) -> float:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        return default
    return max(minimum, value)


def min_interval_seconds() -> float:
    return _env_number("SOCIAL_MCP_SEARCH_MIN_INTERVAL", 20.0)


def hourly_limit() -> int:
    return int(_env_number("SOCIAL_MCP_SEARCH_HOURLY_LIMIT", 12.0))


def daily_limit() -> int:
    return int(_env_number("SOCIAL_MCP_SEARCH_DAILY_LIMIT", 40.0))


def risk_cooldown_seconds() -> float:
    return _env_number("SOCIAL_MCP_RISK_COOLDOWN", 1800.0)


def cache_ttl_seconds() -> float:
    return _env_number("SOCIAL_MCP_SEARCH_CACHE_TTL", 900.0)


def _empty_state() -> dict[str, Any]:
    return {"version": 1, "platforms": {}, "cache": {}}


def _load_state() -> dict[str, Any]:
    try:
        raw = config.search_state_file().read_text(encoding="utf-8")
        data = json.loads(raw)
    except (OSError, ValueError):
        return _empty_state()
    if not isinstance(data, dict):
        return _empty_state()
    state = _empty_state()
    platforms = data.get("platforms")
    if isinstance(platforms, dict):
        state["platforms"] = platforms
    cache = data.get("cache")
    if isinstance(cache, dict):
        state["cache"] = cache
    return state


def _save_state(state: dict[str, Any]) -> None:
    path = config.search_state_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _platform_state(state: dict[str, Any], platform_id: str) -> dict[str, Any]:
    platforms = state.setdefault("platforms", {})
    value = platforms.get(platform_id)
    if not isinstance(value, dict):
        value = {}
        platforms[platform_id] = value
    return value


def _cache_key(platform_id: str, query: str, limit: int) -> str:
    return json.dumps([platform_id, query, limit], ensure_ascii=False)


def check_search_allowed(platform_id: str) -> None:
    """搜索前检查冷却、最小间隔与频率上限；超限时抛出可预期错误。"""
    state = _load_state()
    pstate = _platform_state(state, platform_id)
    now = time.time()

    cooldown_until = pstate.get("cooldown_until", 0)
    if isinstance(cooldown_until, (int, float)) and cooldown_until > now:
        remaining = max(1, int(math.ceil(cooldown_until - now)))
        reason = str(pstate.get("last_reason") or "平台风控或限流")
        raise SocialMcpError(
            f"{platform_id} 搜索处于风控冷却中，需等待约 {remaining} 秒",
            f"上次触发原因：{reason}；冷却期内不会重复请求，请稍后再试。",
        )

    raw_times = pstate.get("search_times", [])
    times = [
        float(t) for t in raw_times if isinstance(t, (int, float)) and 0 <= now - float(t) < _DAY
    ]
    if times:
        last = max(times)
        min_interval = min_interval_seconds()
        wait = min_interval - (now - last)
        if wait > 0:
            raise SocialMcpError(
                f"搜索过于频繁，请等待约 {max(1, int(math.ceil(wait)))} 秒后再试",
                "同一平台的搜索之间需要保留随机的人工间隔，避免连续触发风控。",
            )

    recent_hour = [t for t in times if now - t < _HOUR]
    hourly = hourly_limit()
    if hourly > 0 and len(recent_hour) >= hourly:
        raise SocialMcpError(
            f"已达到每小时搜索上限（{hourly} 次）",
            "请等待一段时间后再搜索，或通过环境变量调整限额。",
        )
    daily = daily_limit()
    if daily > 0 and len(times) >= daily:
        raise SocialMcpError(
            f"已达到每日搜索上限（{daily} 次）",
            "请稍后再试，或通过环境变量调整限额。",
        )


def record_search(platform_id: str) -> None:
    """记录一次实际发起的站点搜索，用于后续限流。"""
    state = _load_state()
    pstate = _platform_state(state, platform_id)
    now = time.time()
    raw_times = pstate.get("search_times", [])
    times = [
        float(t) for t in raw_times if isinstance(t, (int, float)) and 0 <= now - float(t) < _DAY
    ]
    times.append(now)
    pstate["search_times"] = times[-300:]
    _save_state(state)


def record_cooldown(platform_id: str, reason: str) -> None:
    """触发风控后写入冷却窗口，冷却期内拒绝再次访问站点。"""
    seconds = risk_cooldown_seconds()
    if seconds <= 0:
        return
    state = _load_state()
    pstate = _platform_state(state, platform_id)
    until = time.time() + seconds
    current = pstate.get("cooldown_until", 0)
    if not isinstance(current, (int, float)) or until > current:
        pstate["cooldown_until"] = until
    pstate["last_reason"] = reason[:300]
    _save_state(state)


def get_cached_search(platform_id: str, query: str, limit: int) -> list[PostRecord] | None:
    ttl = cache_ttl_seconds()
    if ttl <= 0:
        return None
    state = _load_state()
    cache = state.get("cache", {})
    entry = cache.get(_cache_key(platform_id, query, limit)) if isinstance(cache, dict) else None
    if not isinstance(entry, dict):
        return None
    stored_at = entry.get("stored_at")
    if not isinstance(stored_at, (int, float)) or time.time() - float(stored_at) > ttl:
        return None
    posts = entry.get("posts")
    if not isinstance(posts, list):
        return None
    records: list[PostRecord] = []
    try:
        for item in posts:
            if isinstance(item, dict):
                records.append(PostRecord(**item))
    except TypeError:
        return None
    return records


def store_cached_search(platform_id: str, query: str, limit: int, posts: list[PostRecord]) -> None:
    ttl = cache_ttl_seconds()
    if ttl <= 0 or not posts:
        return
    state = _load_state()
    raw_cache = state.get("cache", {})
    cache: dict[str, Any] = raw_cache if isinstance(raw_cache, dict) else {}
    now = time.time()
    keep_after = now - max(ttl * 4, 3600.0)
    cache = {
        key: value
        for key, value in cache.items()
        if isinstance(value, dict)
        and isinstance(value.get("stored_at"), (int, float))
        and float(value["stored_at"]) >= keep_after
    }
    cache[_cache_key(platform_id, query, limit)] = {
        "stored_at": now,
        "posts": [post.to_dict() for post in posts[:limit]],
    }
    if len(cache) > _MAX_CACHE_ENTRIES:
        newest = sorted(
            cache.items(),
            key=lambda item: float(item[1].get("stored_at", 0)),
            reverse=True,
        )[:_MAX_CACHE_ENTRIES]
        cache = dict(newest)
    state["cache"] = cache
    _save_state(state)
