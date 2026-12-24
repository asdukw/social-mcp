"""平台元数据与适配器基类。"""

from __future__ import annotations

import time
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from ..models import PostRecord

_BLOCKED_STATUS_CODES = {403, 429}
_CHALLENGE_SELECTORS: tuple[str, ...] = (
    'iframe[src*="challenges.cloudflare.com"]',
    'iframe[src*="arkose"]',
    'iframe[title*="captcha" i]',
    'iframe[src*="captcha"]',
    "#challenge-running",
    "#challenge-form",
    '[data-testid="arkose_iframe"]',
    '[id*="captcha"]',
)


async def _challenge_visible(page: Any) -> bool:
    for selector in _CHALLENGE_SELECTORS:
        try:
            locator = page.locator(selector).first
            if await locator.count() > 0 and await locator.is_visible():
                return True
        except Exception:
            continue
    return False


async def blocked_reason(page: Any, response: Any = None) -> str | None:
    """返回页面被限流或人机验证拦截的原因；未命中返回 None。"""
    status = getattr(response, "status", None)
    if isinstance(status, int) and not isinstance(status, bool) and status in _BLOCKED_STATUS_CODES:
        return f"HTTP {status}"
    if await _challenge_visible(page):
        return "页面出现人机验证或风控挑战"
    return None


@dataclass(frozen=True, slots=True)
class Platform:
    """静态平台信息：域名、入口地址与登录 cookie 规则。"""

    id: str
    label: str
    description: str
    domains: tuple[str, ...]
    login_url: str
    home_url: str
    login_cookie_names: tuple[str, ...]
    #: 草稿式发帖页 URL；None 表示该平台尚未适配发帖
    post_url: str | None = None
    #: 为 True 时必须同时满足 login_cookie_names 中的所有 cookie 才视为登录
    login_requires_all_cookies: bool = False

    def matches_url(self, url: str) -> bool:
        host = (urlparse(url).hostname or "").lower()
        return any(host == domain or host.endswith(f".{domain}") for domain in self.domains)

    def is_login_like(self, url: str) -> bool:
        parsed = urlparse(url)
        target = f"{parsed.path}?{parsed.query}".lower()
        return self.matches_url(url) and ("login" in target or "/i/flow" in target)

    def is_error_like(self, url: str) -> bool:
        path = urlparse(url).path.lower()
        return self.matches_url(url) and ("error" in path or "risk" in path)

    def _cookie_domain_matches(self, domain: str) -> bool:
        normalized = domain.lstrip(".").lower()
        return any(normalized == item or normalized.endswith(f".{item}") for item in self.domains)

    def _cookie_is_valid(self, cookie: Mapping[str, Any], name: str) -> bool:
        if cookie.get("name") != name:
            return False
        value = cookie.get("value")
        if not isinstance(value, str) or not value.strip():
            return False
        if not self._cookie_domain_matches(str(cookie.get("domain", ""))):
            return False
        expires = cookie.get("expires")
        expired = isinstance(expires, (int, float)) and 0 < expires <= time.time()
        return not expired

    def has_valid_cookie(self, cookies: Iterable[Mapping[str, Any]], name: str) -> bool:
        """判断是否存在指定名称的非空、未过期且域名匹配的 cookie。"""
        return any(self._cookie_is_valid(cookie, name) for cookie in cookies)

    def _cookie_is_logged_in(self, cookie: Mapping[str, Any]) -> bool:
        name = cookie.get("name")
        return (
            isinstance(name, str)
            and name in self.login_cookie_names
            and self._cookie_is_valid(cookie, name)
        )

    def is_logged_in(self, cookies: Iterable[Mapping[str, Any]]) -> bool:
        """仅基于 cookie 的登录判断；页面状态判定由具体适配器实现。"""
        items = list(cookies)
        if self.login_requires_all_cookies:
            return bool(self.login_cookie_names) and all(
                self.has_valid_cookie(items, name) for name in self.login_cookie_names
            )
        return any(self._cookie_is_logged_in(cookie) for cookie in items)


@dataclass(frozen=True, slots=True)
class DraftResult:
    """平台适配器填入发帖编辑器后的结果。"""

    composer_selector: str
    warning: str | None = None


class PlatformAdapter:
    """平台适配器基类：封装登录态判定与平台特定的 UI 自动化。"""

    platform: Platform

    @property
    def id(self) -> str:
        return self.platform.id

    @property
    def label(self) -> str:
        return self.platform.label

    @property
    def login_url(self) -> str:
        return self.platform.login_url

    @property
    def home_url(self) -> str:
        return self.platform.home_url

    @property
    def post_url(self) -> str | None:
        return self.platform.post_url

    def matches_url(self, url: str) -> bool:
        return self.platform.matches_url(url)

    def is_login_like(self, url: str) -> bool:
        return self.platform.is_login_like(url)

    def is_error_like(self, url: str) -> bool:
        return self.platform.is_error_like(url)

    def can_reuse_for_search(self, url: str) -> bool:
        """该标签页是否可复用于搜索；默认不复用。"""
        return False

    async def raise_if_blocked(
        self, page: Any, response: Any = None, action: str = "执行操作"
    ) -> None:
        """命中 403/429 或验证码挑战时直接报错，不做自动绕过或重试。"""
        from ..errors import SocialMcpError

        reason = await blocked_reason(page, response)
        if reason is None:
            return
        raise SocialMcpError(
            f"{self.label} {action}时被风控拦截（{reason}）",
            "请先在浏览器窗口手动完成验证或稍后再试；确认网络出口与登录态，"
            "并降低搜索 limit。工具不会自动绕过验证码或自动重试。",
        )

    async def check_login(self, context: Any, page: Any | None = None) -> bool:
        """检查登录态；需要页面的平台可在内部创建并关闭临时页面。"""
        raise NotImplementedError

    async def prepare_draft(self, page: Any, text: str, media_paths: Sequence[Path]) -> DraftResult:
        """把内容填入发帖编辑器，不提交发布。"""
        from ..errors import SocialMcpError

        raise SocialMcpError(
            f"{self.label} 发帖草稿尚未适配",
            "当前仅支持 X 的界面自动化草稿",
        )

    async def publish_draft(self, page: Any) -> None:
        """真正点击发布按钮提交当前编辑器内容；调用方负责确认用户已明确授权。"""
        from ..errors import SocialMcpError

        raise SocialMcpError(
            f"{self.label} 发帖尚未适配",
            "当前仅支持 X 的界面自动化发帖",
        )

    async def search(self, page: Any, query: str, limit: int) -> list[PostRecord]:
        """通过已登录的页面执行搜索并返回结构化帖子列表。"""
        from ..errors import SocialMcpError

        raise SocialMcpError(
            f"{self.label} 搜索尚未适配",
            "目前支持 X 与小红书的搜索结果抓取",
        )
