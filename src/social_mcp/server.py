"""MCP 协议适配层：只负责工具注册与参数转发。"""

from __future__ import annotations

import inspect
from typing import Any

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from . import __version__
from .errors import SocialMcpError
from .services import auth, posting, runtime, search

mcp = MCPServer(
    "social-mcp",
    version=__version__,
    instructions=(
        "social-mcp 面向小红书、X、脉脉等海内外社媒。登录态保存在本服务专用的本机 Chromium "
        "浏览器 profile 中。先调用 list_platforms 查看平台，用 open_login 打开可见登录窗口，"
        "用户完成登录后调用 check_login 确认；除 open_login 外其余浏览器操作均使用无头模式。"
        "需要关闭后台浏览器时调用 close_browser。"
        "prepare_post 默认 dry_run=true，只把内容填入发帖编辑器，不会自动发布；"
        "仅当用户明确说允许发帖、可以发帖、确认发布等授权语时，才可传 dry_run=false 真正发布。"
        "search_posts 基于已登录的无头浏览器搜索 X、小红书或脉脉帖子，并保存为结构化 Markdown。"
    ),
)


async def _call_service(func, *args):
    try:
        result = func(*args)
        if inspect.isawaitable(result):
            result = await result
        return result
    except SocialMcpError as exc:
        raise ToolError(str(exc)) from exc


@mcp.tool()
async def list_platforms() -> dict[str, Any]:
    """列出已接入的社媒平台（小红书、X、脉脉）、登录地址与 profile 目录。"""
    return await _call_service(auth.platforms_payload)


@mcp.tool()
async def open_login(platform: str) -> dict[str, Any]:
    """打开有窗口的浏览器并进入指定平台登录页，用户手动扫码或输入账号密码。

    这是唯一使用有窗口浏览器模式的工具；返回值包含 auth_url，若浏览器没有自动弹出，
    可手动打开该授权 URL。

    Args:
        platform: 平台 ID，支持 xiaohongshu（别名 xhs、小红书）、x（别名 twitter）
            与 maimai（别名 脉脉）。
    """
    return await _call_service(auth.open_login, platform)


@mcp.tool()
async def prepare_post(
    platform: str,
    text: str = "",
    media_paths: list[str] | None = None,
    dry_run: bool = True,
) -> dict[str, Any]:
    """打开发帖编辑器并填入文字与媒体；默认 dry run，不点击发布。

    当前仅支持 X（platform="x"）。默认 dry_run=true，只填入内容并保持无头浏览器运行。
    仅当用户明确说出“允许发帖”“可以发帖”“确认发布”等授权语时，调用方才可传
    dry_run=false 真正点击 Post。若已有准备好的草稿，可不传 text/media_paths，仅传
    dry_run=false 提交该草稿。

    Args:
        platform: 平台 ID，目前仅支持 x（别名 twitter）。
        text: 帖子正文；dry run 时与 media_paths 至少提供一项。
        media_paths: 本机媒体文件路径列表，最多 4 个；支持 X 允许的图片或视频格式。
        dry_run: 默认为 true，只填草稿不发布；仅在用户明确授权发布时设为 false。
    """
    return await _call_service(posting.prepare_post, platform, text, media_paths, dry_run)


@mcp.tool()
async def search_posts(
    platform: str,
    query: str,
    limit: int = 10,
    output_path: str | None = None,
) -> dict[str, Any]:
    """基于已登录的无头浏览器搜索指定平台的帖子，并持久化为结构化 Markdown。

    当前支持 X（platform="x"）、小红书（platform="xiaohongshu"）与脉脉（platform="maimai"）。
    结果以帖子为粒度，包含作者、链接、正文/标题、互动数据与媒体链接，默认保存到
    ``SOCIAL_MCP_HOME/exports/``，也可用 output_path 指定输出文件或目录。

    Args:
        platform: 平台 ID，支持 xiaohongshu（别名 xhs、小红书）、x（别名 twitter）
            与 maimai（别名 脉脉）。
        query: 搜索关键词。
        limit: 期望读取的帖子数量，默认 10，最大 50。
        output_path: 可选的 Markdown 输出文件路径或目录；省略时写入默认导出目录。
    """
    return await _call_service(search.search_posts, platform, query, limit, output_path)


@mcp.tool()
async def check_login(platform: str) -> dict[str, Any]:
    """使用无头浏览器检查指定平台是否已登录；不会输出任何 cookie 值。

    Args:
        platform: 平台 ID，支持 xiaohongshu（别名 xhs、小红书）、x（别名 twitter）
            与 maimai（别名 脉脉）。
    """
    return await _call_service(auth.check_login, platform)


@mcp.tool()
async def browser_status() -> dict[str, Any]:
    """查看后台浏览器、可执行文件、专用 profile 与运行模式，不启动浏览器。"""
    return await _call_service(runtime.browser_status)


@mcp.tool()
async def close_browser() -> dict[str, Any]:
    """关闭后台浏览器实例，登录态保留在专用 profile 中。"""
    return await _call_service(runtime.close_browser)


__all__ = ["mcp"]
