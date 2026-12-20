"""CLI 行为测试：--version、--help 与 doctor。"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _run(*args: str, home: Path) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["SOCIAL_MCP_HOME"] = str(home)
    return subprocess.run(
        [sys.executable, "-m", "social_mcp", *args],
        cwd=str(PROJECT_ROOT),
        env=env,
        text=True,
        encoding="utf-8",
        capture_output=True,
        timeout=30,
        check=False,
    )


def test_version_and_help(tmp_path: Path) -> None:
    version = _run("--version", home=tmp_path)
    assert version.returncode == 0
    assert "social-mcp" in version.stdout

    helped = _run("--help", home=tmp_path)
    assert helped.returncode == 0
    assert "serve" in helped.stdout
    assert "doctor" in helped.stdout


def test_doctor_reports_isolated_home(tmp_path: Path) -> None:
    result = _run("doctor", home=tmp_path)
    assert result.returncode == 0
    payload = json.loads(result.stdout)
    assert payload["home"] == str(tmp_path)
    assert payload["running"] is False


def test_setup_json_prints_uvx_config(tmp_path: Path) -> None:
    result = _run("setup", "json", home=tmp_path)
    assert result.returncode == 0
    payload = json.loads(result.stdout)
    server = payload["mcpServers"]["social-mcp"]
    assert server["command"] == "uvx"
    assert "git+https://github.com/asdukw/social-mcp" in server["args"]


def test_setup_codex_dry_run(tmp_path: Path) -> None:
    result = _run("setup", "codex", "--dry-run", "--force", home=tmp_path)
    assert result.returncode == 0
    payload = json.loads(result.stdout)
    assert payload["dry_run"] is True
    commands = payload["commands"]
    assert any(command[1:4] == ["mcp", "add", "social-mcp"] for command in commands)
