"""
客户端组件模块

包含客户端应用组件：
- Web前端
- 桌面客户端
- API接口
"""

from .web import WebClient
from .desktop import DesktopClient
from .api import ClientAPI

__all__ = [
    "WebClient",
    "DesktopClient",
    "ClientAPI",
]