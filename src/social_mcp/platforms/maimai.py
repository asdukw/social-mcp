"""脉脉平台适配器：cookie 登录判定与社区动态搜索。"""

from __future__ import annotations

import contextlib
import json
from typing import Any
from urllib.parse import urlencode, urlparse

from ..browser.actions import PageActions, pause
from ..errors import SocialMcpError
from ..models import PostRecord
from .base import Platform, PlatformAdapter

MAIMAI_PLATFORM = Platform(
    id="maimai",
    label="脉脉",
    description="职场社区、实名动态与行业交流检索",
    domains=("maimai.cn",),
    login_url="https://maimai.cn/platform/login",
    home_url="https://maimai.cn/community/home/recommended",
    # 登录后会同时下发 u 与 access_token；游客态的 session 等 cookie 不算登录
    login_cookie_names=("u", "access_token"),
    login_requires_all_cookies=True,
)

_SEARCH_EXTRACT_JS = """() => {
  const clean = (value) => String(value || '')
    .replace(/\\u00a0/g, ' ')
    .replace(/[ \\t]+\\n/g, '\\n')
    .replace(/\\n{3,}/g, '\\n\\n')
    .trim();
  const parseMetrics = (text) => {
    const metrics = {};
    const patterns = [
      [/([\\d.]+\\s*万?)\\s*赞/, 'likes'],
      [/([\\d.]+\\s*万?)\\s*分享/, 'shares'],
      [/([\\d.]+\\s*万?)\\s*评论/, 'comments'],
    ];
    for (const [pattern, key] of patterns) {
      const match = text.match(pattern);
      if (match) metrics[key] = match[1].replace(/\\s+/g, '');
    }
    return metrics;
  };
  const out = [];
  const seen = new Set();
  const items = Array.from(document.querySelectorAll('li.list-group-item'));
  for (const li of items) {
    let fid = '';
    let efid = '';
    try {
      const key = Object.keys(li).find((name) =>
        name.startsWith('__reactInternalInstance') || name.startsWith('__reactFiber')
      );
      let fiber = key ? li[key] : null;
      for (let i = 0; i < 8 && fiber; i += 1) {
        const props = fiber.memoizedProps;
        const raw = props && props.feed;
        if (raw && typeof raw === 'object') {
          const nested = raw.feed && typeof raw.feed === 'object' ? raw.feed : {};
          fid = String(raw.fid || nested.id || '').trim();
          efid = String(raw.efid || nested.efid || '').trim();
          if (fid) break;
        }
        fiber = fiber.return;
      }
    } catch (e) {}
    const authorEl = li.querySelector(
      '.media-body .font-15, .media-body span.font-15, .font-15.cursor-pointer'
    );
    const author = clean(authorEl ? authorEl.textContent : '');
    const contentEl = li.querySelector('.font-15.m-t-5 p, .font-15.m-t-5');
    const text = clean(contentEl ? (contentEl.innerText || contentEl.textContent) : '');
    const metricsEl = li.querySelector('p.clearfix span.pull-right, p.clearfix');
    const metrics = parseMetrics(clean(metricsEl ? metricsEl.textContent : ''));
    let url = '';
    if (fid) {
      url = 'https://maimai.cn/community/feed-detail/' + encodeURIComponent(fid)
        + '?fid=' + encodeURIComponent(fid);
      if (efid) url += '&efid=' + encodeURIComponent(efid);
    }
    const media = Array.from(
      li.querySelectorAll('.font-15.m-t-5 img, .m-b-5 img, .font-15.m-t-5 video')
    )
      .map((el) => el.currentSrc || el.src || el.getAttribute('data-src') || '')
      .filter(Boolean);
    const firstLine = text.split('\\n').find((line) => line.trim()) || '';
    const key = fid || text || author;
    if (!key || seen.has(key)) continue;
    seen.add(key);
    out.push({
      id: fid,
      url,
      author,
      title: firstLine.trim().slice(0, 100),
      text,
      published_at: '',
      metrics,
      media,
    });
  }
  return JSON.stringify(out);
}"""


def _search_url(query: str) -> str:
    return "https://maimai.cn/web/search_center?" + urlencode(
        {"highlight": "true", "query": query, "type": "feed"}
    )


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
                platform="maimai",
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


class MaimaiAdapter(PlatformAdapter):
    platform = MAIMAI_PLATFORM

    def can_reuse_for_search(self, url: str) -> bool:
        if not self.matches_url(url) or self.is_error_like(url) or self.is_login_like(url):
            return False
        return urlparse(url).path == "/web/search_center"

    async def check_login(self, context: Any, page: Any | None = None) -> bool:
        cookies = await context.cookies()
        return self.platform.is_logged_in(cookies)

    async def search(self, page: Any, query: str, limit: int) -> list[PostRecord]:
        url = _search_url(query)
        try:
            response = await page.goto(url, wait_until="domcontentloaded", timeout=45_000)
        except Exception as exc:
            raise SocialMcpError(
                f"打开脉脉搜索页失败：{exc}",
                "检查网络或代理后重试 search_posts",
            ) from exc
        await self.raise_if_blocked(page, response, "搜索")
        if self.is_login_like(page.url):
            raise SocialMcpError(
                f"{self.label} 登录态已失效或需要登录，无法执行搜索",
                '请先调用 open_login(platform="maimai") 重新登录',
            )

        with contextlib.suppress(Exception):
            await page.wait_for_selector("li.list-group-item", timeout=12_000)
        await pause(page, 600, 1300)

        actions = PageActions(page)
        try:
            collected: list[PostRecord] = []
            seen: set[str] = set()
            stale_rounds = 0
            for _ in range(30):
                added = 0
                for record in await _extract_search_posts(page):
                    key = record.post_id or record.url or record.text or record.author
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
