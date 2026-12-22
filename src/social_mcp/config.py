"""运行期路径：全部由 ``SOCIAL_MCP_HOME`` 控制，默认 ``~/.social-mcp``。"""

from __future__ import annotations

import os
from pathlib import Path


def home_dir() -> Path:
    """服务的数据目录；每次调用时读取环境变量，便于测试与临时隔离。"""
    raw = os.environ.get("SOCIAL_MCP_HOME", "").strip()
    return Path(raw).expanduser() if raw else Path.home() / ".social-mcp"


def profile_root() -> Path:
    """各浏览器独立 profile 的根目录。"""
    return home_dir() / "profiles"


def state_file() -> Path:
    """当前后台浏览器实例的状态文件。"""
    return home_dir() / "browser-session.json"


def browser_log() -> Path:
    """浏览器进程的 stdout/stderr 日志。"""
    return home_dir() / "browser.log"


def exports_dir() -> Path:
    """搜索结果的默认 Markdown 导出目录。"""
    return home_dir() / "exports"


def search_state_file() -> Path:
    """搜索限流、冷却与缓存的状态文件。"""
    return home_dir() / "search-state.json"
