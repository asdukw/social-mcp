"""搜索限流、风控冷却与缓存状态测试。"""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from social_mcp.errors import SocialMcpError
from social_mcp.models import PostRecord
from social_mcp.services import limits


def _post(post_id: str = "1") -> PostRecord:
    return PostRecord(
        platform="xiaohongshu",
        post_id=post_id,
        url=f"https://www.xiaohongshu.com/explore/{post_id}",
        author="作者",
        title="标题",
        text="正文",
    )


def test_cache_round_trip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SOCIAL_MCP_HOME", str(tmp_path))
    monkeypatch.setenv("SOCIAL_MCP_SEARCH_CACHE_TTL", "900")
    assert limits.get_cached_search("xiaohongshu", "咖啡", 10) is None
    limits.store_cached_search("xiaohongshu", "咖啡", 10, [_post()])
    cached = limits.get_cached_search("xiaohongshu", "咖啡", 10)
    assert cached is not None
    assert cached[0].post_id == "1"
    assert cached[0].title == "标题"


def test_cache_disabled_by_zero_ttl(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SOCIAL_MCP_HOME", str(tmp_path))
    monkeypatch.setenv("SOCIAL_MCP_SEARCH_CACHE_TTL", "0")
    limits.store_cached_search("xiaohongshu", "咖啡", 10, [_post()])
    assert limits.get_cached_search("xiaohongshu", "咖啡", 10) is None


def test_min_interval_blocks_rapid_second_search(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SOCIAL_MCP_HOME", str(tmp_path))
    monkeypatch.setenv("SOCIAL_MCP_SEARCH_MIN_INTERVAL", "60")
    limits.record_search("xiaohongshu")
    with pytest.raises(SocialMcpError, match="过于频繁"):
        limits.check_search_allowed("xiaohongshu")


def test_hourly_limit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SOCIAL_MCP_HOME", str(tmp_path))
    monkeypatch.setenv("SOCIAL_MCP_SEARCH_MIN_INTERVAL", "0")
    monkeypatch.setenv("SOCIAL_MCP_SEARCH_HOURLY_LIMIT", "1")
    limits.record_search("xiaohongshu")
    with pytest.raises(SocialMcpError, match="每小时搜索上限"):
        limits.check_search_allowed("xiaohongshu")


def test_cooldown_blocks_until_expiry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SOCIAL_MCP_HOME", str(tmp_path))
    monkeypatch.setenv("SOCIAL_MCP_RISK_COOLDOWN", "60")
    limits.record_cooldown("xiaohongshu", "触发风控")
    with pytest.raises(SocialMcpError, match="风控冷却"):
        limits.check_search_allowed("xiaohongshu")


def test_cooldown_expires(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SOCIAL_MCP_HOME", str(tmp_path))
    monkeypatch.setenv("SOCIAL_MCP_RISK_COOLDOWN", "1")
    limits.record_cooldown("xiaohongshu", "触发风控")
    time.sleep(1.1)
    limits.check_search_allowed("xiaohongshu")
