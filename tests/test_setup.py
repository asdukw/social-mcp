"""智能体接入辅助测试。"""

from __future__ import annotations

import subprocess
from collections.abc import Sequence

import pytest

from social_mcp.errors import SocialMcpError
from social_mcp.services import setup


def test_generic_config_uses_uvx() -> None:
    config = setup.generic_mcp_config()
    server = config["mcpServers"]["social-mcp"]
    assert server["command"] == "uvx"
    assert server["args"][:2] == ["--from", setup.PACKAGE_SPEC]
    assert server["args"][-2:] == ["social-mcp", "serve"]


def test_setup_codex_registers_with_codex_cli(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[list[str]] = []

    def fake_run(command: list[str]) -> subprocess.CompletedProcess[str]:
        calls.append(command)
        if command[1:3] == ["mcp", "get"]:
            return subprocess.CompletedProcess(command, 1, "", "not found")
        return subprocess.CompletedProcess(command, 0, "Added global MCP server 'social-mcp'.", "")

    monkeypatch.setattr(setup.shutil, "which", lambda _: "codex")
    monkeypatch.setattr(setup, "_run", fake_run)

    result = setup.setup_codex()
    assert result["ok"] is True
    assert result["already_configured"] is False
    assert calls[-1] == [
        "codex",
        "mcp",
        "add",
        "social-mcp",
        "--",
        "uvx",
        "--from",
        setup.PACKAGE_SPEC,
        "social-mcp",
        "serve",
    ]


def test_setup_codex_force_replaces_existing(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[list[str]] = []

    def fake_run(command: list[str]) -> subprocess.CompletedProcess[str]:
        calls.append(command)
        if command[1:3] == ["mcp", "get"]:
            return subprocess.CompletedProcess(command, 0, "{}", "")
        return subprocess.CompletedProcess(command, 0, "ok", "")

    monkeypatch.setattr(setup.shutil, "which", lambda _: "codex")
    monkeypatch.setattr(setup, "_run", fake_run)

    result = setup.setup_codex(force=True)
    assert result["already_configured"] is False
    assert calls[1][:4] == ["codex", "mcp", "remove", "social-mcp"]
    assert calls[2][:4] == ["codex", "mcp", "add", "social-mcp"]


def test_setup_codex_dry_run_does_not_modify(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_run(_: Sequence[str]) -> subprocess.CompletedProcess[str]:
        raise AssertionError("dry run 不应执行 codex")

    monkeypatch.setattr(setup.shutil, "which", lambda _: "codex")
    monkeypatch.setattr(setup, "_run", fake_run)

    result = setup.setup_codex(dry_run=True)
    assert result["dry_run"] is True
    assert result["commands"][0][:4] == ["codex", "mcp", "add", "social-mcp"]
    assert result["config_toml"].startswith("[mcp_servers.social-mcp]")


def test_setup_codex_missing_cli_reports_manual_config(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(setup.shutil, "which", lambda _: None)
    with pytest.raises(SocialMcpError, match="未检测到 codex"):
        setup.setup_codex()


def test_setup_codex_already_configured(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_run(command: list[str]) -> subprocess.CompletedProcess[str]:
        assert command[1:3] == ["mcp", "get"]
        return subprocess.CompletedProcess(command, 0, "{}", "")

    monkeypatch.setattr(setup.shutil, "which", lambda _: "codex")
    monkeypatch.setattr(setup, "_run", fake_run)
    result = setup.setup_codex()
    assert result["already_configured"] is True
    assert "--force" in result["message"]
