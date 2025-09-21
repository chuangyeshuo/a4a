"""
基于K8s的分布式AI服务部署方案

这是一个完整的分布式AI服务部署解决方案，包含：
- K8s控制层组件
- Worker节点管理
- P2P网络通信
- 监控自愈系统
- 客户端接口
"""

__version__ = "1.0.0"
__author__ = "AI Deployment Team"
__email__ = "team@distributed-ai.local"

from .control_plane import ControlPlane
from .worker_node import WorkerNode
from .network import NetworkManager
from .monitoring import MonitoringSystem
from .client import ClientAPI

__all__ = [
    "ControlPlane",
    "WorkerNode", 
    "NetworkManager",
    "MonitoringSystem",
    "ClientAPI",
]