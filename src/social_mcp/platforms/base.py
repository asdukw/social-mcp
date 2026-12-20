"""平台元数据与适配器基类。"""

from __future__ import annotations

import time
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from ..models import PostRecord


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

    def _cookie_is_logged_in(self, cookie: Mapping[str, Any]) -> bool:
        if cookie.get("name") not in self.login_cookie_names:
            return False
        value = cookie.get("value")
        if not isinstance(value, str) or not value.strip():
            return False
        if not self._cookie_domain_matches(str(cookie.get("domain", ""))):
            return False
        expires = cookie.get("expires")
        expired = isinstance(expires, (int, float)) and 0 < expires <= time.time()
        return not expired

    def is_logged_in(self, cookies: Iterable[Mapping[str, Any]]) -> bool:
        """仅基于 cookie 的登录判断；页面状态判定由具体适配器实现。"""
        return any(self._cookie_is_logged_in(cookie) for cookie in cookies)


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

    def check_login(self, context: Any, page: Any | None = None) -> bool:
        """检查登录态；需要页面的平台可在内部创建并关闭临时页面。"""
        raise NotImplementedError

    def prepare_draft(self, page: Any, text: str, media_paths: Sequence[Path]) -> DraftResult:
        """把内容填入发帖编辑器，不提交发布。"""
        from ..errors import SocialMcpError

        raise SocialMcpError(
            f"{self.label} 发帖草稿尚未适配",
            "当前仅支持 X 的界面自动化草稿",
        )

    def publish_draft(self, page: Any) -> None:
        """真正点击发布按钮提交当前编辑器内容；调用方负责确认用户已明确授权。"""
        from ..errors import SocialMcpError

        raise SocialMcpError(
            f"{self.label} 发帖尚未适配",
            "当前仅支持 X 的界面自动化发帖",
        )

    def search(self, page: Any, query: str, limit: int) -> list[PostRecord]:
        """通过已登录的页面执行搜索并返回结构化帖子列表。"""
        from ..errors import SocialMcpError

        raise SocialMcpError(
            f"{self.label} 搜索尚未适配",
            "目前支持 X 与小红书的搜索结果抓取",
        )
