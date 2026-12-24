"""搜索服务：基于已登录浏览器抓取帖子并持久化为结构化 Markdown。"""

from __future__ import annotations

import contextlib
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from .. import config
from ..browser.launcher import ensure_browser
from ..errors import RiskControlError, SocialMcpError
from ..models import PostRecord
from ..platforms import get_platform
from ..platforms.base import PlatformAdapter
from . import limits
from .runtime import connected, runtime_lock

MAX_SEARCH_LIMIT = 50


def _slugify(query: str) -> str:
    slug = re.sub(r'[\\/:*?"<>|\s]+', "-", query).strip("-")
    return slug[:40] or "search"


def _render_markdown(
    adapter: PlatformAdapter,
    query: str,
    limit: int,
    posts: list[PostRecord],
    generated_at: str,
) -> str:
    lines = [
        "---",
        f"platform: {adapter.id}",
        f"platform_label: {json.dumps(adapter.label, ensure_ascii=False)}",
        f"query: {json.dumps(query, ensure_ascii=False)}",
        f"limit: {limit}",
        f"count: {len(posts)}",
        f"generated_at: {json.dumps(generated_at)}",
        "---",
        "",
        f"# {adapter.label}搜索：{query}",
        "",
        f"- 平台：{adapter.label}",
        f"- 查询：{query}",
        f"- 返回数量：{len(posts)} / {limit}",
        f"- 生成时间：{generated_at}",
        "",
    ]
    for index, post in enumerate(posts, start=1):
        heading = post.title.strip()
        if not heading and post.text.strip():
            heading = post.text.strip().splitlines()[0]
        heading = (heading or post.url or "(无标题)").replace("\n", " ")[:100]
        lines.extend(
            [
                f"## {index}. {heading}",
                "",
                f"- 作者：{post.author or '未知'}",
                f"- 链接：{post.url or '无'}",
            ]
        )
        if post.published_at:
            lines.append(f"- 发布时间：{post.published_at}")
        if post.metrics:
            metrics = "；".join(f"{key}={value}" for key, value in post.metrics.items())
            lines.append(f"- 互动数据：{metrics}")
        if post.media:
            lines.append(f"- 媒体：{'，'.join(post.media)}")
        lines.append("")
        if post.text.strip() and post.text.strip() != post.title.strip():
            lines.extend(["**正文**", ""])
            for line in post.text.splitlines():
                lines.append(f"> {line}")
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def find_reusable_search_page(context: Any, adapter: Any) -> Any | None:
    """查找可复用的搜索标签页，避免每次搜索新建并关闭标签。"""
    matcher = getattr(adapter, "can_reuse_for_search", None)
    if not callable(matcher):
        return None
    for page in context.pages:
        try:
            if callable(matcher) and matcher(str(page.url)):
                return page
        except Exception:
            continue
    return None


async def search_posts(
    platform_id: str,
    query: str,
    limit: int = 10,
    output_path: str | None = None,
) -> dict[str, Any]:
    """搜索指定平台的帖子，并写入结构化 Markdown 文件。"""
    adapter = get_platform(platform_id)
    query = (query or "").strip()
    if not query:
        raise SocialMcpError("搜索关键词为空", "请提供非空的 query")
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        raise SocialMcpError("limit 必须是正整数")
    if limit > MAX_SEARCH_LIMIT:
        raise SocialMcpError(
            f"limit 超过上限（最多 {MAX_SEARCH_LIMIT} 条）",
            "请减小 limit，避免长时间抓取和触发平台风控",
        )

    now = datetime.now().astimezone()
    generated_at = now.isoformat(timespec="seconds")
    filename = f"{adapter.id}-{now.strftime('%Y%m%d-%H%M%S')}-{_slugify(query)}.md"
    if output_path:
        output = Path(output_path).expanduser().resolve()
        if output.exists() and output.is_dir():
            output = output / filename
    else:
        output = config.exports_dir() / filename

    cached = False
    async with runtime_lock():
        cached_posts = limits.get_cached_search(adapter.id, query, limit)
        if cached_posts is not None:
            posts = cached_posts
            cached = True
        else:
            limits.check_search_allowed(adapter.id)
            session = await ensure_browser(headed=False)
            limits.record_search(adapter.id)
            async with connected(session) as (_, context, _):
                page = find_reusable_search_page(context, adapter)
                if page is None:
                    page = await context.new_page()
                try:
                    if not await adapter.check_login(context, page):
                        raise SocialMcpError(
                            f"尚未登录 {adapter.label}，无法执行搜索",
                            f'请先调用 open_login(platform="{adapter.id}") 完成登录后重试',
                        )
                    posts = await adapter.search(page, query, limit)
                except RiskControlError as exc:
                    limits.record_cooldown(adapter.id, str(exc))
                    with contextlib.suppress(Exception):
                        await page.close()
                    raise
                except Exception:
                    with contextlib.suppress(Exception):
                        await page.close()
                    raise
            limits.store_cached_search(adapter.id, query, limit, posts)

    markdown = _render_markdown(adapter, query, limit, posts, generated_at)
    try:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(markdown, encoding="utf-8")
    except OSError as exc:
        raise SocialMcpError(
            f"写入 Markdown 失败：{exc}",
            "请检查输出目录权限或更换 output_path",
        ) from exc

    return {
        "platform": adapter.id,
        "label": adapter.label,
        "query": query,
        "limit": limit,
        "count": len(posts),
        "posts": [post.to_dict() for post in posts],
        "markdown_path": str(output),
        "generated_at": generated_at,
        "cached": cached,
        "message": (
            f"已命中 {len(posts)} 条缓存帖子，并保存为结构化 Markdown：{output}"
            if cached
            else f"已搜索到 {len(posts)} 条帖子，并保存为结构化 Markdown：{output}"
        ),
    }
