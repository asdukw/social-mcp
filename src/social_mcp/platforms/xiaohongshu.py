"""小红书平台适配器：基于页面状态的登录态判定。"""

from __future__ import annotations

import contextlib
from typing import Any

from .base import Platform, PlatformAdapter

XHS_PLATFORM = Platform(
    id="xiaohongshu",
    label="小红书",
    description="中文生活方式、消费与口碑内容检索",
    domains=("xiaohongshu.com",),
    login_url="https://www.xiaohongshu.com/login",
    home_url="https://www.xiaohongshu.com/explore",
    # 游客态也会下发 web_session，登录态必须看 /explore 页面状态，不能只看 cookie
    login_cookie_names=(),
)

_STATE_JS = """() => {
  const root = window.__INITIAL_STATE__;
  const user = root && root.user;
  if (!user) return null;
  const unwrap = (value) => {
    let current = value;
    for (let i = 0; i < 3; i += 1) {
      if (current && typeof current === 'object') {
        if ('value' in current) { current = current.value; continue; }
        if ('_value' in current) { current = current._value; continue; }
      }
      break;
    }
    return current;
  };
  const loggedIn = unwrap(user.loggedIn);
  if (typeof loggedIn === 'boolean') return loggedIn;
  const info = unwrap(user.userInfo);
  if (info && typeof info === 'object' && typeof info.guest === 'boolean') {
    return info.guest === false;
  }
  return null;
}"""


class XiaohongshuAdapter(PlatformAdapter):
    platform = XHS_PLATFORM

    def check_login(self, context: Any, page: Any | None = None) -> bool:
        temporary = page is None
        target = context.new_page() if page is None else page
        try:
            return self._check_login_on_page(target)
        finally:
            if temporary:
                with contextlib.suppress(Exception):
                    target.close()

    def _check_login_on_page(self, page: Any) -> bool:
        try:
            page.goto(
                self.home_url,
                wait_until="domcontentloaded",
                timeout=45_000,
            )
        except Exception:
            return False
        if self.is_error_like(page.url) or self.is_login_like(page.url):
            return False

        with contextlib.suppress(Exception):
            page.wait_for_function(
                "() => Boolean(window.__INITIAL_STATE__ && window.__INITIAL_STATE__.user)",
                timeout=8000,
            )

        value: Any = None
        with contextlib.suppress(Exception):
            value = page.evaluate(_STATE_JS)
        if isinstance(value, bool):
            return value

        # 页面状态结构改版时的 DOM 兜底
        try:
            for selector in (".login-container", ".qrcode-img", ".login-btn"):
                if page.locator(selector).first.is_visible():
                    return False
            for selector in (".side-bar .user", ".user-avatar", ".right-box .user", ".nav-user"):
                if page.locator(selector).first.is_visible():
                    return True
        except Exception:
            pass
        return False
