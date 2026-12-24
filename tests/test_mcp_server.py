"""MCP stdio 端到端测试：启动真实服务进程并调用不启动浏览器的工具。"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _payload(result) -> dict:
    assert result.is_error is not True
    assert result.structured_content is not None
    return result.structured_content


def _params(tmp_path: Path) -> StdioServerParameters:
    return StdioServerParameters(
        command=sys.executable,
        args=["-m", "social_mcp"],
        cwd=str(PROJECT_ROOT),
        env={"SOCIAL_MCP_HOME": str(tmp_path)},
    )


def test_stdio_server_lists_and_calls_safe_tools(tmp_path: Path) -> None:
    async def run() -> None:
        async with (
            stdio_client(_params(tmp_path)) as (read_stream, write_stream),
            ClientSession(read_stream, write_stream) as session,
        ):
            init = await session.initialize()
            assert init.server_info.name == "social-mcp"

            listed = await session.list_tools()
            names = {tool.name for tool in listed.tools}
            assert {
                "list_platforms",
                "open_login",
                "prepare_post",
                "search_posts",
                "check_login",
                "browser_status",
                "close_browser",
            } <= names
            assert "get_login_qr" not in names

            platforms = _payload(await session.call_tool("list_platforms", {}))
            assert [item["id"] for item in platforms["platforms"]] == [
                "xiaohongshu",
                "x",
                "maimai",
            ]
            assert platforms["profile_root"] == str(tmp_path / "profiles")

            status = _payload(await session.call_tool("browser_status", {}))
            assert status["running"] is False
            assert status["home"] == str(tmp_path)

            unknown = await session.call_tool("open_login", {"platform": "nope"})
            assert unknown.is_error is True
            text = "".join(getattr(item, "text", "") for item in unknown.content)
            assert "不支持的平台" in text

            empty_post = await session.call_tool("prepare_post", {"platform": "x"})
            assert empty_post.is_error is True
            empty_text = "".join(getattr(item, "text", "") for item in empty_post.content)
            assert "内容为空" in empty_text

            publish_without_draft = await session.call_tool(
                "prepare_post", {"platform": "x", "dry_run": False}
            )
            assert publish_without_draft.is_error is True
            publish_text = "".join(
                getattr(item, "text", "") for item in publish_without_draft.content
            )
            assert "没有可发布的草稿" in publish_text

            empty_search = await session.call_tool("search_posts", {"platform": "x", "query": ""})
            assert empty_search.is_error is True
            search_text = "".join(getattr(item, "text", "") for item in empty_search.content)
            assert "搜索关键词为空" in search_text

            closed = _payload(await session.call_tool("close_browser", {}))
            assert closed["closed"] is False

    asyncio.run(run())


def test_tool_schema_mentions_login_flow(tmp_path: Path) -> None:
    async def run() -> None:
        async with (
            stdio_client(_params(tmp_path)) as (read_stream, write_stream),
            ClientSession(read_stream, write_stream) as session,
        ):
            await session.initialize()
            listed = await session.list_tools()
            tools = {tool.name: tool for tool in listed.tools}
            assert "open_login" in tools
            assert tools["open_login"].input_schema["required"] == ["platform"]
            assert tools["prepare_post"].input_schema["required"] == ["platform"]
            assert tools["prepare_post"].input_schema["properties"]["dry_run"]["default"] is True
            assert tools["search_posts"].input_schema["required"] == ["platform", "query"]
            assert "小红书" in (tools["list_platforms"].description or "")
            assert "脉脉" in (tools["list_platforms"].description or "")

    asyncio.run(run())
