"""可预期的业务错误。

MCP 工具层会把这些错误转成 ``ToolError``，让客户端看到中文原因与处理建议，
而不是统一变成“工具执行失败”的通用错误。
"""

from __future__ import annotations


class SocialMcpError(Exception):
    """带处理建议的业务异常。"""

    def __init__(self, message: str, hint: str = "") -> None:
        self.message = message
        self.hint = hint
        super().__init__(f"{message}；{hint}" if hint else message)


class PlatformError(SocialMcpError):
    """平台标识不存在或不受支持。"""


class BrowserNotFoundError(SocialMcpError):
    """本机没有可用的 Chrome / Edge / Chromium。"""


class BrowserStartError(SocialMcpError):
    """浏览器启动失败或等待 DevTools 端口超时。"""


class BrowserControlError(SocialMcpError):
    """通过 CDP 操作浏览器失败。"""


class RiskControlError(SocialMcpError):
    """平台返回风控、限流或人机验证拦截。"""
