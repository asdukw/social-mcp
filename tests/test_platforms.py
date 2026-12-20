"""平台适配器与登录 cookie 判定的离线测试。"""

from __future__ import annotations

import pytest

from social_mcp.errors import PlatformError
from social_mcp.platforms import get_platform, list_platforms


def test_platform_registry_order_and_aliases() -> None:
    assert [item.id for item in list_platforms()] == ["xiaohongshu", "x"]
    assert get_platform("xhs").id == "xiaohongshu"
    assert get_platform("小红书").id == "xiaohongshu"
    assert get_platform("twitter").id == "x"
    with pytest.raises(PlatformError):
        get_platform("unknown")


def test_x_cookie_login_requires_auth_token_on_x_domain() -> None:
    platform = get_platform("x").platform
    assert not platform.is_logged_in([])
    assert not platform.is_logged_in(
        [{"name": "guest_id", "value": "v1", "domain": ".x.com", "expires": -1}]
    )
    assert platform.is_logged_in(
        [{"name": "auth_token", "value": "abc", "domain": ".x.com", "expires": -1}]
    )
    assert not platform.is_logged_in(
        [{"name": "auth_token", "value": "", "domain": ".x.com", "expires": -1}]
    )
    assert not platform.is_logged_in(
        [{"name": "auth_token", "value": "abc", "domain": ".example.com", "expires": -1}]
    )


def test_xiaohongshu_cookie_alone_is_not_login_signal() -> None:
    adapter = get_platform("xiaohongshu")
    alive = {"name": "web_session", "value": "session", "domain": ".xiaohongshu.com", "expires": -1}
    # 游客态也会收到 web_session，登录态改由适配器检查首页状态
    assert not adapter.platform.is_logged_in([alive])
    assert adapter.post_url is None
    assert get_platform("x").post_url == "https://x.com/compose/post"


def test_url_matching_and_login_markers() -> None:
    x = get_platform("x")
    xhs = get_platform("xiaohongshu")
    assert x.matches_url("https://x.com/home")
    assert x.matches_url("https://mobile.twitter.com/home")
    assert not x.matches_url("https://example.com/x.com")
    assert x.is_login_like("https://x.com/i/flow/login")
    assert xhs.matches_url("https://www.xiaohongshu.com/explore")
    assert xhs.is_login_like("https://www.xiaohongshu.com/login?redirectPath=x")
    assert xhs.is_error_like("https://www.xiaohongshu.com/website-login/error")
