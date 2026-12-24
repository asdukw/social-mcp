"""发帖服务：默认 dry run 只填入编辑器，用户明确授权时才真正发布。"""

from __future__ import annotations

import contextlib
from pathlib import Path
from typing import Any

from ..browser.launcher import current_session, ensure_browser
from ..errors import SocialMcpError
from ..platforms import get_platform
from .runtime import connected, find_platform_page, runtime_lock


def _resolve_media_paths(media_paths: list[str] | None) -> list[Path]:
    if not media_paths:
        return []
    if len(media_paths) > 4:
        raise SocialMcpError(
            "媒体文件数量超过 X 单条帖子限制（最多 4 个）",
            "请减少到最多 4 张图片或 1 个视频",
        )
    resolved: list[Path] = []
    missing: list[str] = []
    for raw in media_paths:
        candidate = Path(raw).expanduser().resolve()
        if candidate.is_file():
            resolved.append(candidate)
        else:
            missing.append(str(candidate))
    if missing:
        raise SocialMcpError(
            f"媒体文件不存在：{'、'.join(missing)}",
            "请提供本机可访问的文件绝对路径",
        )
    return resolved


async def prepare_post(
    platform_id: str,
    text: str = "",
    media_paths: list[str] | None = None,
    dry_run: bool = True,
) -> dict[str, Any]:
    """在平台发帖编辑器中填入内容；默认 dry run，不点击发布。"""
    adapter = get_platform(platform_id)
    if adapter.post_url is None:
        raise SocialMcpError(
            f"{adapter.label} 发帖尚未适配",
            '当前仅支持 X（platform="x"）的界面自动化发帖',
        )
    text = text or ""
    media = _resolve_media_paths(media_paths)
    has_input = bool(text.strip() or media)

    if dry_run and not has_input:
        raise SocialMcpError("帖子内容为空", "请至少提供 text 或 media_paths")
    if not dry_run and not has_input:
        live = current_session()
        if live is None or live.headed:
            raise SocialMcpError(
                "没有可发布的草稿",
                "请先调用 prepare_post 填入内容，或提供 text/media_paths 后传入 dry_run=false",
            )

    async with runtime_lock():
        if dry_run or has_input:
            session = await ensure_browser(headed=False)
        else:
            live = current_session()
            if live is None or live.headed:
                raise SocialMcpError(
                    "没有可发布的草稿",
                    "请先调用 prepare_post 填入内容，或提供 text/media_paths 后传入 dry_run=false",
                )
            session = live

        async with connected(session) as (_, context, _):
            if not await adapter.check_login(context):
                raise SocialMcpError(
                    f"尚未登录 {adapter.label}，无法进行发帖操作",
                    f'请先调用 open_login(platform="{adapter.id}") 完成登录后重试',
                )
            page = find_platform_page(context, adapter)
            if page is None:
                page = await context.new_page()

            draft = await adapter.prepare_draft(page, text, media) if has_input else None
            if not dry_run:
                await adapter.publish_draft(page)

            with contextlib.suppress(Exception):
                await page.bring_to_front()
            page_url = page.url

        if dry_run:
            message = (
                "已把内容填入 X 发帖编辑器，当前为 dry run，未自动发布。"
                "请在浏览器窗口检查文字与媒体，确认无误后手动点击 Post / 发帖。"
            )
        else:
            message = "已点击 X 发帖按钮并检测到编辑器关闭，帖子已发布。请在浏览器中确认。"

        return {
            "platform": adapter.id,
            "label": adapter.label,
            "prepared": has_input,
            "published": not dry_run,
            "dry_run": dry_run,
            "mode": "published" if not dry_run else "dry_run",
            "text_length": len(text),
            "media_count": len(media),
            "media_paths": [str(path) for path in media],
            "composer_selector": draft.composer_selector if draft is not None else None,
            "url": page_url,
            "browser": session.browser.label,
            "profile": str(session.browser.profile_dir),
            "message": message,
            "warning": draft.warning if draft is not None else None,
        }
