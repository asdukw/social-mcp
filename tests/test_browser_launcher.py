"""浏览器探测、启动参数与端口文件解析的离线测试。"""

from __future__ import annotations

from pathlib import Path

import pytest

from social_mcp import config
from social_mcp.browser import launcher
from social_mcp.errors import BrowserNotFoundError


def test_detect_browser_missing_explicit_path(tmp_path: Path) -> None:
    missing = tmp_path / "chrome.exe"
    with pytest.raises(BrowserNotFoundError):
        launcher.detect_browser(str(missing))


def test_detect_browser_override(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    exe = tmp_path / "msedge.exe"
    exe.write_text("dummy", encoding="utf-8")
    monkeypatch.setenv("SOCIAL_MCP_BROWSER_PATH", str(exe))
    browser = launcher.detect_browser()
    assert browser is not None
    assert browser.name == "edge"
    assert browser.path == exe


def test_detect_browser_none_when_no_candidates(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SOCIAL_MCP_BROWSER_PATH", raising=False)
    monkeypatch.delenv("CHROME_EXECUTABLE_PATH", raising=False)
    monkeypatch.setattr(launcher, "_candidate_paths", lambda: iter(()))
    assert launcher.detect_browser() is None


def test_launch_args_use_dedicated_profile(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SOCIAL_MCP_HOME", str(tmp_path))
    monkeypatch.delenv("SOCIAL_MCP_PROXY", raising=False)
    monkeypatch.setattr(launcher, "_resolve_proxy", lambda: ("", ""))
    browser = launcher.Browser(
        "chrome", Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")
    )

    headed = launcher._launch_args(browser, headed=True)
    assert "--remote-debugging-port=0" in headed
    assert f"--user-data-dir={config.profile_root() / 'chrome'}" in headed
    assert "--headless=new" not in headed
    assert "--disable-blink-features=AutomationControlled" in headed
    assert headed[-1] == "about:blank"
    assert not any(arg.startswith("--proxy-server") for arg in headed)

    headless = launcher._launch_args(browser, headed=False)
    assert "--headless=new" in headless

    monkeypatch.setenv("SOCIAL_MCP_PROXY", "http://127.0.0.1:7897")
    proxied = launcher._launch_args(browser, headed=True)
    assert "--proxy-server=http://127.0.0.1:7897" in proxied
    bypass = next(arg for arg in proxied if arg.startswith("--proxy-bypass-list="))
    assert "*.xiaohongshu.com" in bypass


def test_launch_args_auto_proxy_bypasses_domestic_domains(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SOCIAL_MCP_HOME", str(tmp_path))
    monkeypatch.delenv("SOCIAL_MCP_PROXY", raising=False)
    monkeypatch.setattr(launcher, "_resolve_proxy", lambda: ("http://127.0.0.1:7897", ""))
    browser = launcher.Browser(
        "chrome", Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")
    )
    args = launcher._launch_args(browser, headed=True)
    assert "--proxy-server=http://127.0.0.1:7897" in args
    bypass = next(arg for arg in args if arg.startswith("--proxy-bypass-list="))
    assert "xiaohongshu.com" in bypass
    assert "xhscdn.com" in bypass
    assert "maimai.cn" in bypass
    assert "taou.com" in bypass


def test_read_port_file(tmp_path: Path) -> None:
    assert launcher._read_port_file(tmp_path) is None
    (tmp_path / launcher.PORT_FILE_NAME).write_text(
        "9222\n/devtools/browser/abc\n", encoding="utf-8"
    )
    assert launcher._read_port_file(tmp_path) == (9222, "/devtools/browser/abc")
    (tmp_path / launcher.PORT_FILE_NAME).write_text("not-a-port\n", encoding="utf-8")
    assert launcher._read_port_file(tmp_path) is None
