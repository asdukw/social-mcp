"""登录服务：打开平台登录页与检查登录态。"""

from __future__ import annotations

import contextlib
from typing import Any

from .. import config
from ..browser.launcher import current_session, ensure_browser
from ..errors import RiskControlError, SocialMcpError
from ..platforms import get_platform, list_platforms
from . import limits
from .runtime import connected, find_platform_page, runtime_lock

_NAVIGATION_TIMEOUT_MS = 45_000


def platforms_payload() -> dict[str, Any]:
    return {
        "platforms": [
            {
                "id": adapter.id,
                "label": adapter.label,
                "description": adapter.platform.description,
                "login_url": adapter.login_url,
                "home_url": adapter.home_url,
            }
            for adapter in list_platforms()
        ],
        "profile_root": str(config.profile_root()),
        "note": "登录态保存在本服务专用的浏览器 profile 中，不会读写用户日常浏览器配置。",
    }


async def open_login(platform_id: str) -> dict[str, Any]:
    """打开有窗口的浏览器并定位到平台登录页；同时返回可手动打开的授权 URL。"""
    adapter = get_platform(platform_id)
    auth_url = adapter.login_url
    async with runtime_lock():
        try:
            session = await ensure_browser(headed=True)
        except SocialMcpError as exc:
            return {
                "platform": adapter.id,
                "label": adapter.label,
                "logged_in": False,
                "action": "browser_unavailable",
                "auth_url": auth_url,
                "url": auth_url,
                "browser": None,
                "profile": None,
                "message": (f"未能自动打开浏览器：{exc}。请修复后重试；授权 URL：{auth_url}"),
                "warning": str(exc),
            }

        warning: str | None = None
        try:
            async with connected(session) as (_, context, _):
                page = find_platform_page(context, adapter)
                created = page is None
                if page is None:
                    page = await context.new_page()
                logged_in_before = await adapter.check_login(context, page)

                current_url = page.url
                if logged_in_before:
                    should_navigate = (
                        created
                        or not adapter.matches_url(current_url)
                        or adapter.is_login_like(current_url)
                        or adapter.is_error_like(current_url)
                    )
                    target = adapter.home_url
                else:
                    should_navigate = (
                        created
                        or not adapter.matches_url(current_url)
                        or not adapter.is_login_like(current_url)
                        or adapter.is_error_like(current_url)
                    )
                    target = auth_url

                if should_navigate:
                    try:
                        await page.goto(
                            target,
                            wait_until="domcontentloaded",
                            timeout=_NAVIGATION_TIMEOUT_MS,
                        )
                    except Exception as exc:
                        warning = f"页面加载未完成：{exc}"

                with contextlib.suppress(Exception):
                    await page.bring_to_front()

                logged_in = logged_in_before
                page_url = page.url
        except Exception as exc:
            if isinstance(exc, RiskControlError):
                limits.record_cooldown(adapter.id, str(exc))
            return {
                "platform": adapter.id,
                "label": adapter.label,
                "logged_in": False,
                "action": "browser_error",
                "auth_url": auth_url,
                "url": auth_url,
                "browser": session.browser.label,
                "profile": str(session.browser.profile_dir),
                "message": (f"浏览器已启动但未能打开登录页：{exc}。请重试；授权 URL：{auth_url}"),
                "warning": str(exc),
            }

        if logged_in:
            message = "已检测到登录态，可直接使用该平台。"
            action = "already_logged_in"
        elif warning:
            message = (
                "登录窗口已打开，但页面加载未完成；请检查网络后重试，或直接在窗口中完成登录。"
                f"若浏览器没有自动打开，请手动访问授权 URL：{auth_url}"
            )
            action = "login_page_opened"
        else:
            message = (
                "登录窗口已打开，请在浏览器中完成登录（扫码或账号密码），"
                "保持窗口打开并调用 check_login 确认。"
                f"若浏览器没有自动打开，请手动访问授权 URL：{auth_url}"
            )
            action = "login_page_opened"

        return {
            "platform": adapter.id,
            "label": adapter.label,
            "logged_in": logged_in,
            "action": action,
            "auth_url": auth_url,
            "url": page_url,
            "browser": session.browser.label,
            "profile": str(session.browser.profile_dir),
            "message": message,
            "warning": warning,
        }


def _check_login_page(context: Any, adapter: Any) -> Any | None:
    page = find_platform_page(context, adapter)
    if page is not None:
        return page
    for candidate in context.pages:
        try:
            if candidate.url == "about:blank":
                return candidate
        except Exception:
            continue
    return None


async def check_login(platform_id: str) -> dict[str, Any]:
    """检查平台登录态；没有运行中的浏览器时启动有窗口实例并保持运行。"""
    adapter = get_platform(platform_id)
    async with runtime_lock():
        live = current_session()
        checked_with = "running_browser"
        browser_label: str
        profile: str
        try:
            if live is not None:
                browser_label = live.browser.label
                profile = str(live.browser.profile_dir)
                async with connected(live) as (_, context, _):
                    page = _check_login_page(context, adapter)
                    logged_in = await adapter.check_login(context, page)
            else:
                checked_with = "launched_browser"
                session = await ensure_browser(headed=True)
                browser_label = session.browser.label
                profile = str(session.browser.profile_dir)
                async with connected(session) as (_, context, _):
                    page = _check_login_page(context, adapter)
                    logged_in = await adapter.check_login(context, page)
        except RiskControlError as exc:
            limits.record_cooldown(adapter.id, str(exc))
            raise

        return {
            "platform": adapter.id,
            "label": adapter.label,
            "logged_in": logged_in,
            "checked_with": checked_with,
            "browser": browser_label,
            "profile": profile,
            "message": (
                "已登录。"
                if logged_in
                else "未检测到登录态；请先调用 open_login 打开登录窗口，完成登录后再检查。"
            ),
        }
