"""小红书平台适配器：基于页面状态的登录态判定。"""

from __future__ import annotations

import contextlib
import json
import logging
import time
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse

from ..browser.actions import PageActions, pause
from ..errors import RiskControlError, SocialMcpError
from ..models import PostRecord
from .base import Platform, PlatformAdapter

logger = logging.getLogger("social_mcp.platforms.xiaohongshu")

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

_SEARCH_EXTRACT_JS = """() => {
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
  const out = [];
  const seen = new Set();
  const push = (raw) => {
    const id = String(raw.id || '').trim();
    const url = String(raw.url || '').trim();
    const key = id || url;
    if (!key || seen.has(key)) return;
    seen.add(key);
    const metrics = {};
    for (const [keyName, value] of Object.entries(raw.metrics || {})) {
      const text = String(value || '').trim();
      if (text) metrics[keyName] = text;
    }
    out.push({
      id,
      url,
      author: String(raw.author || '').trim(),
      title: String(raw.title || '').trim(),
      text: String(raw.text || raw.title || '').trim(),
      published_at: String(raw.published_at || '').trim(),
      metrics,
      media: Array.isArray(raw.media) ? raw.media.filter(Boolean) : [],
    });
  };

  try {
    const root = window.__INITIAL_STATE__;
    const search = root && root.search;
    const feeds = unwrap(search && search.feeds);
    if (Array.isArray(feeds)) {
      for (const item of feeds) {
        if (!item || typeof item !== 'object') continue;
        const nc = item.noteCard || item.note_card || item.note || {};
        const user = nc.user || {};
        const info = nc.interactInfo || nc.interact_info || {};
        const cover = nc.cover || {};
        const id = item.id || nc.noteId || nc.note_id || '';
        const token = item.xsecToken || item.xsec_token || '';
        const title = nc.displayTitle || nc.display_title || nc.title || '';
        const author = user.nickname || user.nickName || user.nick_name || user.name || '';
        const likes = info.likedCount || info.liked_count || '';
        const collects = info.collectedCount || info.collected_count || '';
        const comments = info.commentCount || info.comment_count || '';
        const shared = info.sharedCount || info.shared_count || '';
        const coverUrl = cover.urlDefault || cover.url_default || cover.urlPre || cover.url_pre || '';
        let url = item.url || '';
        if (id) {
          url = 'https://www.xiaohongshu.com/explore/' + id;
          if (token) {
            url += '?xsec_token=' + encodeURIComponent(token) + '&xsec_source=pc_search';
          }
        }
        push({
          id, url, author, title, text: title, published_at: '',
          metrics: {likes, collects, comments, shared},
          media: coverUrl ? [coverUrl] : [],
        });
      }
    }
  } catch (e) {}

  if (out.length) return JSON.stringify(out);

  const anchors = Array.from(document.querySelectorAll('a[href*="/explore/"], a[href*="/search_result/"]'));
  for (const anchor of anchors) {
    const hrefRaw = anchor.getAttribute('href') || '';
    let href = hrefRaw;
    try { href = new URL(hrefRaw, location.origin).href; } catch (e) {}
    const idMatch = href.match(/\\/(?:explore|search_result)\\/([a-f0-9]+)/i);
    if (!idMatch) continue;
    const id = idMatch[1];
    if (seen.has(id)) continue;
    const card = anchor.closest('section') || anchor.closest('.note-item') || anchor;
    if (card.classList && (card.classList.contains('query-note-item') || card.closest('.query-note-item'))) continue;
    const titleEl = card.querySelector('.title, .note-title, a.title');
    let title = titleEl ? (titleEl.textContent || '').trim() : '';
    if (!title) {
      const text = (card.innerText || '').trim();
      title = text.split('\\n').map(s => s.trim()).filter(Boolean)[0] || '';
    }
    const authorEl = card.querySelector('.author-wrapper .name, .author .name, .author-name, [class*="author"] .name, .nickname');
    let author = authorEl ? (authorEl.textContent || '').trim() : '';
    if (!author) {
      const userLink = card.querySelector('a[href*="/user/profile/"]');
      if (userLink) author = (userLink.innerText || '').trim().split('\\n')[0] || '';
    }
    const likeEl = card.querySelector('.like-wrapper .count, [class*="like"] .count, .like-count');
    const likes = likeEl ? (likeEl.textContent || '').trim() : '';
    const timeEl = card.querySelector('.author .time, .time');
    const published = timeEl ? (timeEl.textContent || '').trim() : '';
    const coverImg = card.querySelector('.cover img, img');
    const cover = coverImg ? (coverImg.currentSrc || coverImg.src || coverImg.getAttribute('data-src') || '') : '';
    push({
      id, url: href, author, title, text: title, published_at: published,
      metrics: likes ? {likes} : {},
      media: cover ? [cover] : [],
    });
  }
  return JSON.stringify(out);
}"""

_SEARCH_INPUT_SELECTORS = (
    "textarea#search-input-in-feeds",
    "textarea#search-input-ai",
    "#search-input",
    "input.search-input",
    'input[placeholder*="搜索"]',
    'textarea[placeholder*="搜索"]',
)


def _network_risk_info(url: str) -> tuple[str, str] | None:
    """识别小红书网络风控错误页，返回 (错误码, 提示文案)。"""
    parsed = urlparse(url)
    params = parse_qs(parsed.query)
    code = (params.get("error_code") or [""])[0]
    message = (params.get("error_msg") or [""])[0]
    is_risk = (
        code == "300012" or "网络" in message or "风险" in message or "risk" in parsed.path.lower()
    )
    if not is_risk:
        return None
    if "/website-login/error" not in parsed.path and "risk" not in parsed.path.lower():
        return None
    return code, message


async def _wait_for_visible_selector(
    page: Any, selectors: tuple[str, ...], timeout_ms: int
) -> str | None:
    deadline = time.monotonic() + timeout_ms / 1000
    while True:
        for selector in selectors:
            try:
                locator = page.locator(selector).first
                if await locator.count() > 0 and await locator.is_visible():
                    return selector
            except Exception:
                continue
        if time.monotonic() >= deadline:
            return None
        await pause(page, 180, 240)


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


async def _extract_search_posts(page: Any) -> list[PostRecord]:
    try:
        raw = await page.evaluate(_SEARCH_EXTRACT_JS)
    except Exception:
        return []
    if not isinstance(raw, str) or not raw:
        return []
    try:
        items = json.loads(raw)
    except ValueError:
        return []
    if not isinstance(items, list):
        return []
    records: list[PostRecord] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        metrics_raw = item.get("metrics") or {}
        metrics = (
            {str(key): str(value) for key, value in metrics_raw.items()}
            if isinstance(metrics_raw, dict)
            else {}
        )
        media_raw = item.get("media") or []
        media = [str(entry) for entry in media_raw] if isinstance(media_raw, list) else []
        records.append(
            PostRecord(
                platform="xiaohongshu",
                post_id=str(item.get("id") or ""),
                url=str(item.get("url") or ""),
                author=str(item.get("author") or ""),
                title=str(item.get("title") or ""),
                text=str(item.get("text") or ""),
                published_at=str(item.get("published_at") or ""),
                metrics=metrics,
                media=media,
            )
        )
    return records


class XiaohongshuAdapter(PlatformAdapter):
    platform = XHS_PLATFORM

    def can_reuse_for_search(self, url: str) -> bool:
        if not self.matches_url(url) or self.is_error_like(url) or self.is_login_like(url):
            return False
        path = urlparse(url).path
        return path == "/explore" or path.startswith("/search_result")

    def _raise_if_network_risk(self, url: str) -> None:
        info = _network_risk_info(url)
        if info is None:
            return
        code, message = info
        detail = f"（错误码 {code}）" if code else ""
        raise RiskControlError(
            f"小红书触发网络风控{detail}：{message or '当前网络存在风险'}",
            "这是出口 IP 或网络层拦截，继续重试或更换浏览器指纹无效；"
            "请切换到手机热点或干净代理，等待一段时间后再试。",
        )

    async def _open_search_entry(self, page: Any, actions: PageActions, query: str) -> None:
        if "/explore" not in page.url:
            try:
                response = await page.goto(
                    self.home_url,
                    wait_until="domcontentloaded",
                    timeout=45_000,
                )
            except Exception as exc:
                raise SocialMcpError(
                    f"打开小红书首页失败：{exc}",
                    "检查网络或代理后重试 search_posts",
                ) from exc
            await self.raise_if_blocked(page, response, "搜索")
            self._raise_if_network_risk(page.url)
        await pause(page, 600, 1300)

        search_selector = await _wait_for_visible_selector(page, _SEARCH_INPUT_SELECTORS, 4000)
        if search_selector is not None:
            try:
                await actions.type(search_selector, query)
                await pause(page, 180, 420)
                await actions.press("Enter")
                deadline = time.monotonic() + 5
                while time.monotonic() < deadline:
                    self._raise_if_network_risk(page.url)
                    if "/search_result" in page.url:
                        return
                    await pause(page, 250, 500)
            except SocialMcpError:
                raise
            except Exception:
                pass
            self._raise_if_network_risk(page.url)
            logger.info("小红书首页搜索框未跳转搜索结果页，回退到搜索页 URL")

        url = "https://www.xiaohongshu.com/search_result?" + urlencode(
            {"keyword": query, "source": "web_search_result_notes"}
        )
        try:
            response = await page.goto(url, wait_until="domcontentloaded", timeout=45_000)
        except Exception as exc:
            raise SocialMcpError(
                f"打开小红书搜索页失败：{exc}",
                "检查网络或代理后重试 search_posts",
            ) from exc
        await self.raise_if_blocked(page, response, "搜索")
        self._raise_if_network_risk(page.url)

    async def search(self, page: Any, query: str, limit: int) -> list[PostRecord]:
        actions = PageActions(page)
        try:
            await self._open_search_entry(page, actions, query)
            self._raise_if_network_risk(page.url)
            if (
                self.is_login_like(page.url)
                or self.is_error_like(page.url)
                or await self._login_modal_visible(page)
            ):
                raise SocialMcpError(
                    f"{self.label} 登录态已失效或需要登录，无法执行搜索",
                    '请先调用 open_login(platform="xiaohongshu") 重新登录',
                )

            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                self._raise_if_network_risk(page.url)
                if await _extract_search_posts(page):
                    break
                await pause(page, 300, 550)

            collected: list[PostRecord] = []
            seen: set[str] = set()
            stale_rounds = 0
            for _ in range(30):
                self._raise_if_network_risk(page.url)
                added = 0
                for record in await _extract_search_posts(page):
                    key = record.post_id or record.url
                    if key and key not in seen:
                        seen.add(key)
                        collected.append(record)
                        added += 1
                        if len(collected) >= limit:
                            return collected[:limit]
                stale_rounds = stale_rounds + 1 if added == 0 else 0
                if stale_rounds >= 6:
                    break
                with contextlib.suppress(Exception):
                    await actions.scroll_page(distance=1400)
            return collected[:limit]
        finally:
            await actions.dispose()

    async def _login_modal_visible(self, page: Any) -> bool:
        for selector in (".login-container", ".login-modal"):
            try:
                locator = page.locator(selector).first
                if await locator.count() > 0 and await locator.is_visible():
                    return True
            except Exception:
                continue
        return False

    async def check_login(self, context: Any, page: Any | None = None) -> bool:
        temporary = page is None
        target = await context.new_page() if page is None else page
        try:
            return await self._check_login_on_page(target)
        finally:
            if temporary:
                with contextlib.suppress(Exception):
                    await target.close()

    async def _check_login_on_page(self, page: Any) -> bool:
        if not page.url.startswith(self.home_url):
            try:
                await page.goto(
                    self.home_url,
                    wait_until="domcontentloaded",
                    timeout=45_000,
                )
            except Exception:
                return False
        self._raise_if_network_risk(page.url)
        if self.is_error_like(page.url) or self.is_login_like(page.url):
            return False

        with contextlib.suppress(Exception):
            await page.wait_for_function(
                "() => Boolean(window.__INITIAL_STATE__ && window.__INITIAL_STATE__.user)",
                timeout=8000,
            )

        value: Any = None
        with contextlib.suppress(Exception):
            value = await page.evaluate(_STATE_JS)
        if isinstance(value, bool):
            return value

        # 页面状态结构改版时的 DOM 兜底
        try:
            for selector in (".login-container", ".qrcode-img", ".login-btn"):
                if await page.locator(selector).first.is_visible():
                    return False
            for selector in (".side-bar .user", ".user-avatar", ".right-box .user", ".nav-user"):
                if await page.locator(selector).first.is_visible():
                    return True
        except Exception:
            pass
        return False
