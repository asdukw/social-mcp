"""智能体接入辅助：生成通用 MCP 配置，或调用 Codex CLI 注册服务。"""

from __future__ import annotations

import shutil
import subprocess
from typing import Any

from ..errors import SocialMcpError

SERVER_NAME = "social-mcp"
PACKAGE_SPEC = "git+https://github.com/asdukw/social-mcp"
LAUNCH_ARGS = ["uvx", "--from", PACKAGE_SPEC, SERVER_NAME, "serve"]


def generic_mcp_config() -> dict[str, Any]:
    """返回适用于常见 MCP 宿主的 JSON 配置片段。"""
    return {
        "mcpServers": {
            SERVER_NAME: {
                "command": "uvx",
                "args": ["--from", PACKAGE_SPEC, SERVER_NAME, "serve"],
            }
        }
    }


def codex_toml() -> str:
    return (
        f"[mcp_servers.{SERVER_NAME}]\n"
        'command = "uvx"\n'
        f'args = ["--from", "{PACKAGE_SPEC}", "{SERVER_NAME}", "serve"]\n'
    )


def _run(command: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command,
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=True,
        check=False,
    )


def setup_codex(*, force: bool = False, dry_run: bool = False) -> dict[str, Any]:
    """通过 ``codex mcp add`` 注册 social-mcp。"""
    codex = shutil.which("codex")
    executable = codex or "codex"

    if dry_run:
        return {
            "ok": True,
            "agent": "codex",
            "already_configured": False,
            "dry_run": True,
            "name": SERVER_NAME,
            "command": LAUNCH_ARGS,
            "commands": [[executable, "mcp", "add", SERVER_NAME, "--", *LAUNCH_ARGS]],
            "message": "dry run：未修改 Codex 配置。",
            "config_toml": codex_toml(),
        }

    if codex is None:
        raise SocialMcpError(
            "未检测到 codex 命令",
            "请先安装 Codex CLI，或使用 social-mcp setup json 获取手动配置；"
            f"Codex 配置也可手动写入 ~/.codex/config.toml：\n{codex_toml()}",
        )

    probe = _run([codex, "mcp", "get", SERVER_NAME, "--json"])
    existing = probe.returncode == 0

    if existing and not force:
        return {
            "ok": True,
            "agent": "codex",
            "already_configured": True,
            "dry_run": dry_run,
            "name": SERVER_NAME,
            "command": LAUNCH_ARGS,
            "message": "Codex 已存在 social-mcp 配置；如需覆盖请追加 --force。",
            "config_toml": codex_toml(),
        }

    if existing:
        _run([codex, "mcp", "remove", SERVER_NAME])

    result = _run([codex, "mcp", "add", SERVER_NAME, "--", *LAUNCH_ARGS])
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        raise SocialMcpError(
            f"注册 Codex MCP 失败：{detail or '未知错误'}",
            f"可手动执行：codex mcp add {SERVER_NAME} -- {' '.join(LAUNCH_ARGS)}",
        )

    return {
        "ok": True,
        "agent": "codex",
        "already_configured": False,
        "dry_run": False,
        "name": SERVER_NAME,
        "command": LAUNCH_ARGS,
        "message": "已注册到 Codex；重启 Codex 后可用 codex mcp list 查看。",
        "stdout": result.stdout.strip(),
        "config_toml": codex_toml(),
    }
