"""命令行入口：配置日志并以 stdio 启动 MCP 服务。"""

from __future__ import annotations

import logging
import sys

from .server import mcp


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        stream=sys.stderr,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    mcp.run(transport="stdio")
