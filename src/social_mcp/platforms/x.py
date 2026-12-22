"""X（Twitter）平台适配器：cookie 登录判定与发帖编辑器 UI 自动化。"""

from __future__ import annotations

import contextlib
import json
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any
from urllib.parse import urlencode, urlparse

from ..browser.actions import PageActions, pause
from ..errors import SocialMcpError
from ..models import PostRecord
from .base import DraftResult, Platform, PlatformAdapter

X_PLATFORM = Platform(
    id="x",
    label="X（Twitter）",
    description="海外实时信息、推文与话题检索",
    domains=("x.com", "twitter.com"),
    login_url="https://x.com/i/flow/login",
    home_url="https://x.com/home",
    login_cookie_names=("auth_token",),
    post_url="https://x.com/compose/post",
)

_COMPOSER_SELECTORS: tuple[tuple[str, str], ...] = (
    ('[role="dialog"] textarea', "textarea"),
    ('[role="dialog"] [contenteditable="true"][role="textbox"]', "contenteditable"),
    ('[data-testid="tweetTextarea_0"]', "contenteditable"),
)
_MEDIA_INPUT_SELECTORS = (
    '[role="dialog"] input[type="file"]',
    'input[data-testid="fileInput"]',
    'input[type="file"]',
)
_MEDIA_PREVIEW_SELECTORS = (
    '[role="dialog"] img[src^="blob:"]',
    '[role="dialog"] video',
    '[role="dialog"] [data-testid="attachments"]',
    '[data-testid="attachments"]',
)
_COMPOSE_BUTTON_SELECTORS = (
    'a[data-testid="SideNav_NewTweet_Button"]',
    'a[href="/compose/post"]',
)
_POST_BUTTON_SELECTORS = (
    '[data-testid="tweetButton"]',
    '[data-testid="tweetButtonInline"]',
)
_POST_BUTTON_LABELS = {"post", "发帖", "发布", "tweet", "推文"}
_SEARCH_EXTRACT_JS = """() => {
  const articles = Array.from(document.querySelectorAll('article[data-testid="tweet"]'));
  const out = [];
  const seen = new Set();
  for (const article of articles) {
    const link = article.querySelector('a[href*="/status/"]');
    if (!link) continue;
    let href = link.href || link.getAttribute('href') || '';
    try { href = new URL(href, location.origin).href; } catch (e) {}
    href = href.split('?')[0];
    const idMatch = href.match(/\\/status\\/(\\d+)/);
    const id = idMatch ? idMatch[1] : '';
    if (!id || seen.has(id)) continue;
    seen.add(id);
    const textEl = article.querySelector('[data-testid="tweetText"]');
    const text = textEl ? (textEl.innerText || textEl.textContent || '').trim() : '';
    const userEl = article.querySelector('[data-testid="User-Name"]');
    const lines = userEl ? (userEl.innerText || '').split('\\n').map(s => s.trim()).filter(Boolean) : [];
    const handle = lines.find(s => s.startsWith('@')) || '';
    const author = lines.find(s => s && !s.startsWith('@') && !s.includes('·')) || handle.replace(/^@/, '') || '';
    const timeEl = article.querySelector('time');
    const published = timeEl ? (timeEl.getAttribute('datetime') || timeEl.innerText || '') : '';
    const metrics = {};
    for (const key of ['reply', 'retweet', 'like', 'bookmark']) {
      const btn = article.querySelector(`[data-testid="${key}"]`);
      if (btn) {
        const label = (btn.getAttribute('aria-label') || btn.innerText || '').trim();
        if (label) metrics[key] = label;
      }
    }
    const media = Array.from(article.querySelectorAll('[data-testid="tweetPhoto"] img'))
      .map(img => img.currentSrc || img.src || '')
      .filter(Boolean);
    out.push({id, url: href, author, text, published_at: published, metrics, media});
  }
  return JSON.stringify(out);
}"""


async def _wait_for_composer(
    page: Any, timeout_ms: int
) -> tuple[Any | None, str | None, str | None]:
    deadline = time.monotonic() + timeout_ms / 1000
    while True:
        for selector, kind in _COMPOSER_SELECTORS:
            try:
                locator = page.locator(selector).first
                if await locator.count() > 0 and await locator.is_visible():
                    return locator, kind, selector
            except Exception:
                continue
        if time.monotonic() >= deadline:
            return None, None, None
        await pause(page, 180, 240)


async def _wait_for_visible(
    page: Any, selectors: tuple[str, ...], timeout_ms: int
) -> tuple[Any | None, str | None]:
    deadline = time.monotonic() + timeout_ms / 1000
    while True:
        for selector in selectors:
            try:
                locator = page.locator(selector).first
                if await locator.count() > 0 and await locator.is_visible():
                    return locator, selector
            except Exception:
                continue
        if time.monotonic() >= deadline:
            return None, None
        await pause(page, 180, 240)


async def _wait_for_attached(page: Any, selectors: tuple[str, ...], timeout_ms: int) -> Any | None:
    deadline = time.monotonic() + timeout_ms / 1000
    while True:
        for selector in selectors:
            try:
                locator = page.locator(selector).first
                if await locator.count() > 0:
                    return locator
            except Exception:
                continue
        if time.monotonic() >= deadline:
            return None
        await pause(page, 180, 240)


def _normalize_text(value: str) -> str:
    return value.replace("\r\n", "\n").strip()


async def _read_composer_text(locator: Any, kind: str) -> str:
    try:
        if kind == "textarea":
            value = await locator.input_value()
        else:
            value = await locator.inner_text()
    except Exception:
        return ""
    return _normalize_text(str(value))


async def _fill_composer(
    page: Any,
    locator: Any,
    kind: str,
    selector: str,
    text: str,
    actions: PageActions,
) -> None:
    expected = _normalize_text(text)
    existing = await _read_composer_text(locator, kind)
    if existing and existing != expected:
        raise SocialMcpError(
            "X 发帖编辑器已有未发送内容，为避免覆盖已停止",
            "请在浏览器窗口中处理现有草稿后重试 prepare_post",
        )
    if not expected or existing == expected:
        return

    try:
        await actions.paste(selector, text)
    except Exception as exc:
        raise SocialMcpError(
            "无法操作 X 发帖编辑器",
            f"编辑器可能被弹窗或验证码遮挡：{exc}",
        ) from exc
    await pause(page, 100, 260)

    actual = await _read_composer_text(locator, kind)
    if actual != expected:
        with contextlib.suppress(Exception):
            await locator.fill(text)
        await pause(page, 100, 260)
        actual = await _read_composer_text(locator, kind)
    if actual != expected:
        raise SocialMcpError(
            "未能把文字完整写入 X 发帖编辑器",
            "请在浏览器窗口中手动检查或输入内容",
        )


async def _button_label(locator: Any) -> str:
    try:
        label = (await locator.inner_text() or "").strip()
    except Exception:
        label = ""
    if not label:
        with contextlib.suppress(Exception):
            label = (await locator.get_attribute("aria-label") or "").strip()
    return label


async def _find_post_button(page: Any, timeout_ms: int = 15000) -> Any:
    deadline = time.monotonic() + timeout_ms / 1000
    saw_disabled = False
    while True:
        candidates: list[Any] = []
        for selector in _POST_BUTTON_SELECTORS:
            try:
                locator = page.locator(selector).first
                if await locator.count() > 0 and await locator.is_visible():
                    candidates.append(locator)
            except Exception:
                continue
        try:
            dialog_buttons = page.locator('[role="dialog"] button')
            for locator in await dialog_buttons.all():
                if not await locator.is_visible():
                    continue
                if (await _button_label(locator)).lower() in _POST_BUTTON_LABELS:
                    candidates.append(locator)
        except Exception:
            pass

        for candidate in candidates:
            try:
                if await candidate.is_enabled():
                    return candidate
                saw_disabled = True
            except Exception:
                continue

        if time.monotonic() >= deadline:
            if saw_disabled:
                raise SocialMcpError(
                    "发帖按钮当前不可用",
                    "请检查媒体是否仍在上传，或正文是否超出 X 限制",
                )
            raise SocialMcpError(
                "未找到 X 发帖按钮",
                "X 页面可能改版，请手动点击 Post / 发帖",
            )
        await pause(page, 200, 320)


async def _has_media_preview(page: Any) -> bool:
    for selector in _MEDIA_PREVIEW_SELECTORS:
        try:
            locator = page.locator(selector).first
            if await locator.count() > 0 and await locator.is_visible():
                return True
        except Exception:
            continue
    return False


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
        text = str(item.get("text") or "")
        first_line = next((line.strip() for line in text.splitlines() if line.strip()), "")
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
                platform="x",
                post_id=str(item.get("id") or ""),
                url=str(item.get("url") or ""),
                author=str(item.get("author") or ""),
                title=first_line[:100],
                text=text,
                published_at=str(item.get("published_at") or ""),
                metrics=metrics,
                media=media,
            )
        )
    return records


class XAdapter(PlatformAdapter):
    platform = X_PLATFORM

    def can_reuse_for_search(self, url: str) -> bool:
        if not self.matches_url(url) or self.is_error_like(url) or self.is_login_like(url):
            return False
        return urlparse(url).path.startswith("/search")

    async def check_login(self, context: Any, page: Any | None = None) -> bool:
        cookies = await context.cookies()
        return self.platform.is_logged_in(cookies)

    async def search(self, page: Any, query: str, limit: int) -> list[PostRecord]:
        url = "https://x.com/search?" + urlencode({"q": query, "src": "typed_query", "f": "live"})
        try:
            response = await page.goto(url, wait_until="domcontentloaded", timeout=45_000)
        except Exception as exc:
            raise SocialMcpError(
                f"打开 X 搜索页失败：{exc}",
                "检查网络或代理后重试 search_posts",
            ) from exc
        await self.raise_if_blocked(page, response, "搜索")
        if self.is_login_like(page.url):
            raise SocialMcpError(
                f"{self.label} 登录态已失效，无法执行搜索",
                '请先调用 open_login(platform="x") 重新登录',
            )

        with contextlib.suppress(Exception):
            await page.wait_for_selector('article[data-testid="tweet"]', timeout=12_000)
        await pause(page, 600, 1300)

        actions = PageActions(page)
        try:
            collected: list[PostRecord] = []
            seen: set[str] = set()
            stale_rounds = 0
            for _ in range(30):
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

    async def prepare_draft(self, page: Any, text: str, media_paths: Sequence[Path]) -> DraftResult:
        locator, kind, selector = await self._open_composer(page)
        if locator is None or kind is None or selector is None:  # pragma: no cover
            raise SocialMcpError("未找到 X 发帖编辑器", "请重新打开页面后重试")
        actions = PageActions(page)
        try:
            await _fill_composer(page, locator, kind, selector, text, actions)
        finally:
            await actions.dispose()

        warning: str | None = None
        if media_paths:
            media_input = await _wait_for_attached(page, _MEDIA_INPUT_SELECTORS, 8000)
            if media_input is None:
                raise SocialMcpError(
                    "未找到 X 媒体上传输入框",
                    "X 页面可能改版，请手动在浏览器窗口中添加媒体",
                )
            try:
                await media_input.set_input_files([str(path) for path in media_paths])
            except Exception as exc:
                raise SocialMcpError(
                    f"添加媒体文件失败：{exc}",
                    "请检查文件格式与大小是否符合 X 限制",
                ) from exc
            preview, _ = await _wait_for_visible(page, _MEDIA_PREVIEW_SELECTORS, 8000)
            if preview is None:
                warning = "已选择媒体文件，但未确认上传预览；请在浏览器窗口中检查媒体是否加载完成。"

        return DraftResult(composer_selector=selector, warning=warning)

    async def publish_draft(self, page: Any) -> None:
        locator, kind, _ = await _wait_for_composer(page, 1200)
        if locator is None or kind is None:
            raise SocialMcpError(
                "未找到 X 发帖编辑器",
                "请先调用 prepare_post 填入内容后再发布",
            )
        if not await _read_composer_text(locator, kind) and not await _has_media_preview(page):
            raise SocialMcpError(
                "发帖编辑器为空",
                "请先调用 prepare_post 填入文字或媒体后再发布",
            )

        button = await _find_post_button(page)
        await pause(page, 250, 700)
        actions = PageActions(page)
        try:
            await actions.click_locator(button)
        except Exception as exc:
            raise SocialMcpError(
                "点击发帖按钮失败",
                f"请检查浏览器窗口后重试：{exc}",
            ) from exc
        finally:
            await actions.dispose()

        combined = ", ".join(selector for selector, _ in _COMPOSER_SELECTORS)
        try:
            await page.locator(combined).first.wait_for(state="hidden", timeout=20000)
        except Exception as exc:
            raise SocialMcpError(
                "已点击发帖按钮，但未能确认发布是否成功",
                "请检查浏览器中是否已出现帖子；为防重复发布，工具不会自动重试",
            ) from exc

    async def _open_composer(self, page: Any) -> tuple[Any, str, str]:
        compose_url = self.post_url
        if compose_url is None:  # pragma: no cover - 元数据保证存在
            raise SocialMcpError(f"{self.label} 发帖草稿尚未适配")

        if self.matches_url(page.url):
            locator, kind, selector = await _wait_for_composer(page, 600)
            if locator is not None and kind is not None and selector is not None:
                return locator, kind, selector

        try:
            response = await page.goto(
                compose_url,
                wait_until="domcontentloaded",
                timeout=45_000,
            )
        except Exception as exc:
            raise SocialMcpError(
                f"打开发帖页失败：{exc}",
                "检查网络或代理后重试 prepare_post",
            ) from exc
        await self.raise_if_blocked(page, response, "打开发帖编辑器")
        if self.is_login_like(page.url):
            raise SocialMcpError(
                f"{self.label} 登录态已失效，无法打开发帖编辑器",
                '请先调用 open_login(platform="x") 重新登录',
            )

        locator, kind, selector = await _wait_for_composer(page, 15000)
        if locator is not None and kind is not None and selector is not None:
            return locator, kind, selector

        try:
            home_response = await page.goto(
                self.home_url,
                wait_until="domcontentloaded",
                timeout=45_000,
            )
        except Exception:
            home_response = None
        if home_response is not None:
            await self.raise_if_blocked(page, home_response, "打开发帖编辑器")
        actions = PageActions(page)
        try:
            for button_selector in _COMPOSE_BUTTON_SELECTORS:
                try:
                    button = page.locator(button_selector).first
                    if await button.count() > 0:
                        await actions.click(button_selector)
                        break
                except Exception:
                    continue
        finally:
            await actions.dispose()
        locator, kind, selector = await _wait_for_composer(page, 10000)
        if locator is not None and kind is not None and selector is not None:
            return locator, kind, selector
        raise SocialMcpError(
            f"未能找到 {self.label} 发帖编辑器",
            "页面可能改版或登录态失效，请重新调用 open_login 后重试",
        )
