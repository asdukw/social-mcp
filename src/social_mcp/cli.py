"""命令行入口：MCP stdio 服务与本地诊断工具。"""

from __future__ import annotations

import argparse
import json
import logging
import shutil
import sys
from collections.abc import Sequence

from . import __version__
from .errors import SocialMcpError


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


def _setup(args: argparse.Namespace) -> None:
    from .services import setup

    agent = args.agent
    if agent is None:
        agent = "codex" if shutil.which("codex") else "json"
    if agent == "json":
        print(json.dumps(setup.generic_mcp_config(), ensure_ascii=False, indent=2))
        return
    try:
        result = setup.setup_codex(force=args.force, dry_run=args.dry_run)
    except SocialMcpError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        raise SystemExit(1) from exc
    print(json.dumps(result, ensure_ascii=False, indent=2))


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="social-mcp",
        description="社媒 MCP 服务：复用本机 Chromium 独立 profile 登录，支持 X 发帖自动化",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    subparsers = parser.add_subparsers(dest="command")
    serve = subparsers.add_parser("serve", help="以 stdio 启动 MCP 服务（默认）")
    serve.set_defaults(func=_serve)
    doctor = subparsers.add_parser("doctor", help="检查本机浏览器、profile 与当前运行实例")
    doctor.set_defaults(func=_doctor)
    setup_parser = subparsers.add_parser(
        "setup", help="快速接入智能体：注册 Codex 或输出通用 MCP JSON 配置"
    )
    setup_parser.add_argument(
        "agent",
        nargs="?",
        choices=("codex", "json"),
        help="目标智能体；省略时优先 codex，未安装则输出 json",
    )
    setup_parser.add_argument("--force", action="store_true", help="覆盖已存在的 Codex 配置")
    setup_parser.add_argument(
        "--dry-run", action="store_true", help="只展示将执行的命令，不修改配置"
    )
    setup_parser.set_defaults(func=_setup)
    return parser


def main(argv: Sequence[str] | None = None) -> None:
    parser = _build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.command is None:
        _serve(args)
        return
    args.func(args)
