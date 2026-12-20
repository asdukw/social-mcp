"""命令行入口：MCP stdio 服务与本地诊断工具。"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from collections.abc import Sequence

from . import __version__


def _serve(_: argparse.Namespace) -> None:
    logging.basicConfig(
        level=logging.INFO,
        stream=sys.stderr,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    from .server import mcp

    mcp.run(transport="stdio")


def _doctor(_: argparse.Namespace) -> None:
    from .services import runtime

    print(json.dumps(runtime.browser_status(), ensure_ascii=False, indent=2))


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="social-mcp",
        description="社媒 MCP 服务：复用本机 Chromium 独立 profile 登录，支持帖子搜索与 X 发帖自动化",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    subparsers = parser.add_subparsers(dest="command")
    serve = subparsers.add_parser("serve", help="以 stdio 启动 MCP 服务（默认）")
    serve.set_defaults(func=_serve)
    doctor = subparsers.add_parser("doctor", help="检查本机浏览器、profile 与当前运行实例")
    doctor.set_defaults(func=_doctor)
    return parser


def main(argv: Sequence[str] | None = None) -> None:
    parser = _build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.command is None:
        _serve(args)
        return
    args.func(args)
