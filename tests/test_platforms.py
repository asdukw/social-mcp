"""平台适配器与登录 cookie 判定的离线测试。"""

from __future__ import annotations

import asyncio

import pytest

from social_mcp.errors import PlatformError
from social_mcp.platforms import get_platform, list_platforms


def test_platform_registry_order_and_aliases() -> None:
    assert [item.id for item in list_platforms()] == ["xiaohongshu", "x", "maimai"]
    assert get_platform("xhs").id == "xiaohongshu"
    assert get_platform("小红书").id == "xiaohongshu"
    assert get_platform("twitter").id == "x"
    assert get_platform("脉脉").id == "maimai"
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


def test_maimai_cookie_login_requires_u_and_access_token_on_maimai_domain() -> None:
    platform = get_platform("maimai").platform
    guest = [{"name": "session", "value": "guest", "domain": "maimai.cn", "expires": -1}]
    u = {"name": "u", "value": "123", "domain": ".maimai.cn", "expires": -1}
    token = {"name": "access_token", "value": "token", "domain": ".maimai.cn", "expires": -1}
    assert not platform.is_logged_in(guest)
    assert not platform.is_logged_in([u])
    assert not platform.is_logged_in([token])
    assert platform.is_logged_in([u, token])
    assert platform.has_valid_cookie([u, token], "u")
    assert platform.has_valid_cookie([u, token], "access_token")
    assert not platform.has_valid_cookie([u], "access_token")
    expired = [{**u, "expires": 1}, token]
    assert not platform.has_valid_cookie(expired, "u")
    wrong_domain = [{**u, "domain": ".example.com"}, token]
    assert not platform.has_valid_cookie(wrong_domain, "u")


def test_maimai_adapter_requires_both_cookies() -> None:
    class FakeContext:
        def __init__(self, cookies: list[dict[str, object]]) -> None:
            self._cookies = cookies

        async def cookies(self) -> list[dict[str, object]]:
            return self._cookies

    adapter = get_platform("maimai")
    u = {"name": "u", "value": "123", "domain": ".maimai.cn", "expires": -1}
    token = {"name": "access_token", "value": "token", "domain": ".maimai.cn", "expires": -1}

    async def check(cookies: list[dict[str, object]]) -> bool:
        return await adapter.check_login(FakeContext(cookies))

    assert asyncio.run(check([u])) is False
    assert asyncio.run(check([token])) is False
    assert asyncio.run(check([u, token])) is True
    assert adapter.post_url is None


def test_url_matching_and_login_markers() -> None:
    x = get_platform("x")
    xhs = get_platform("xiaohongshu")
    maimai = get_platform("maimai")
    assert x.matches_url("https://x.com/home")
    assert x.matches_url("https://mobile.twitter.com/home")
    assert not x.matches_url("https://example.com/x.com")
    assert x.is_login_like("https://x.com/i/flow/login")
    assert xhs.matches_url("https://www.xiaohongshu.com/explore")
    assert xhs.is_login_like("https://www.xiaohongshu.com/login?redirectPath=x")
    assert xhs.is_error_like("https://www.xiaohongshu.com/website-login/error")
    assert maimai.matches_url("https://maimai.cn/community/home/recommended")
    assert maimai.matches_url("https://www.maimai.cn/web/search_center")
    assert not maimai.matches_url("https://example.com/maimai.cn")
    assert maimai.is_login_like("https://maimai.cn/platform/login?to=x")
    assert maimai.can_reuse_for_search("https://maimai.cn/web/search_center?query=x")
    assert not maimai.can_reuse_for_search("https://maimai.cn/community/home/recommended")
