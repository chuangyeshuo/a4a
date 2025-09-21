
"""
节点发现服务

实现分布式节点发现机制：
- 引导节点管理
- DHT分布式哈希表
- 节点路由表
- 网络拓扑维护
"""

import asyncio
import logging
import json
import hashlib
import time
import socket
from typing import Dict, List, Optional, Set, Tuple
from datetime import datetime, timedelta
from dataclasses import dataclass, field
from enum import Enum
import aiohttp
import aiofiles

logger = logging.getLogger(__name__)

class NodeStatus(Enum):
    """节点状态枚举"""
    UNKNOWN = "unknown"
    ALIVE = "alive"
    SUSPECT = "suspect"
    DEAD = "dead"

@dataclass
class NodeInfo:
    """节点信息"""
    node_id: str
    address: str
    port: int
    public_key: str = ""
    capabilities: List[str] = field(default_factory=list)
    region: str = "unknown"
    status: NodeStatus = NodeStatus.UNKNOWN
    last_seen: datetime = field(default_factory=datetime.now)
    latency: float = 0.0
    reliability: float = 1.0
    version: str = "1.0.0"
    
    def __post_init__(self):
        if isinstance(self.status, str):
            self.status = NodeStatus(self.status)

@dataclass
class DHTEntry:
    """DHT条目"""
    key: str
    value: str
    node_id: str
    timestamp: datetime = field(default_factory=datetime.now)
    ttl: int = 3600  # 1小时TTL

class NodeDiscovery:
    """节点发现服务类"""
    
    def __init__(self, node_id: str, listen_port: int = 8080):
        self.node_id = node_id
        self.listen_port = listen_port
        
        # 节点管理
        self.nodes: Dict[str, NodeInfo] = {}
        self.bootstrap_nodes: List[Tuple[str, int]] = []
        self.routing_table: Dict[str, List[str]] = {}
        
        # DHT分布式哈希表
        self.dht_table: Dict[str, DHTEntry] = {}
        self.dht_replicas = 3  # 每个键的副本数
        
        # 网络配置
        self.max_nodes = 1000
        self.discovery_interval = 60  # 1分钟发现间隔
        self.heartbeat_interval = 30  # 30秒心跳间隔
        self.node_timeout = 300  # 5分钟超时
        
        # 网络统计
        self.stats = {
            "discovery_requests": 0,
            "discovery_responses": 0,
            "heartbeats_sent": 0,
            "heartbeats_received": 0,
            "nodes_discovered": 0,
            "nodes_lost": 0,
            "start_time": datetime.now()
        }
        
        # 服务状态
        self.running = False
        self.server = None
        
        logger.info(f"节点发现服务初始化完成，节点ID: {node_id}")
    
    async def start(self, bootstrap_nodes: List[Tuple[str, int]] = None):
        """启动节点发现服务"""
        try:
            self.running = True
            
            if bootstrap_nodes:
                self.bootstrap_nodes = bootstrap_nodes
            
            # 启动HTTP服务器
            from aiohttp import web
            app = web.Application()
            self._setup_routes(app)
            
            runner = web.AppRunner(app)
            await runner.setup()
            
            site = web.TCPSite(runner, '0.0.0.0', self.listen_port)
            await site.start()
            
            # 启动后台任务
            tasks = [
                asyncio.create_task(self._discovery_loop()),
                asyncio.create_task(self._heartbeat_loop()),
                asyncio.create_task(self._maintenance_loop())
            ]
            
            # 初始发现
            await self._bootstrap_discovery()
            
            logger.info(f"节点发现服务启动成功，监听端口: {self.listen_port}")
            
            # 等待任务完成
            await asyncio.gather(*tasks)
            
        except Exception as e:
            logger.error(f"启动节点发现服务失败: {str(e)}")
            raise
    
    async def stop(self):
        """停止节点发现服务"""
        try:
            self.running = False
            
            if self.server:
                await self.server.cleanup()
            
            logger.info("节点发现服务已停止")
            
        except Exception as e:
            logger.error(f"停止节点发现服务失败: {str(e)}")
    
    def _setup_routes(self, app):
        """设置HTTP路由"""
        from aiohttp import web
        
        app.router.add_get('/discovery/nodes', self._handle_get_nodes)
        app.router.add_post('/discovery/register', self._handle_register_node)
        app.router.add_post('/discovery/heartbeat', self._handle_heartbeat)
        app.router.add_get('/discovery/ping', self._handle_ping)
        app.router.add_get('/discovery/stats', self._handle_get_stats)
        
        # DHT路由
        app.router.add_get('/dht/{key}', self._handle_dht_get)
        app.router.add_put('/dht/{key}', self._handle_dht_put)
        app.router.add_delete('/dht/{key}', self._handle_dht_delete)
    
    async def _handle_get_nodes(self, request):
        """处理获取节点列表请求"""
        try:
            from aiohttp import web
            
            # 获取查询参数
            region = request.query.get('region')
            capability = request.query.get('capability')
            status = request.query.get('status')
            limit = int(request.query.get('limit', 100))
            
            # 过滤节点
            filtered_nodes = []
            for node in self.nodes.values():
                if region and node.region != region:
                    continue
                if capability and capability not in node.capabilities:
                    continue
                if status and node.status.value != status:
                    continue
                
                filtered_nodes.append({
                    "node_id": node.node_id,
                    "address": node.address,
                    "port": node.port,
                    "capabilities": node.capabilities,
                    "region": node.region,
                    "status": node.status.value,
                    "last_seen": node.last_seen.isoformat(),
                    "latency": node.latency,
                    "reliability": node.reliability,
                    "version": node.version
                })
            
            # 限制返回数量
            filtered_nodes = filtered_nodes[:limit]
            
            self.stats["discovery_responses"] += 1
            
            return web.json_response({
                "nodes": filtered_nodes,
                "total": len(filtered_nodes),
                "timestamp": datetime.now().isoformat()
            })
            
        except Exception as e:
            logger.error(f"处理获取节点列表请求失败: {str(e)}")
            return web.json_response({"error": str(e)}, status=500)
    
    async def _handle_register_node(self, request):
        """处理节点注册请求"""
        try:
            from aiohttp import web
            
            data = await request.json()
            
            node_info = NodeInfo(
                node_id=data["node_id"],
                address=data["address"],
                port=data["port"],
                public_key=data.get("public_key", ""),
                capabilities=data.get("capabilities", []),
                region=data.get("region", "unknown"),
                version=data.get("version", "1.0.0")
            )
            
            # 验证节点信息
            if not self._validate_node_info(node_info):
                return web.json_response({"error": "无效的节点信息"}, status=400)
            
            # 注册节点
            await self._register_node(node_info)
            
            # 返回已知节点列表
            known_nodes = []
            for node in list(self.nodes.values())[:20]:  # 最多返回20个节点
                if node.node_id != node_info.node_id:
                    known_nodes.append({
                        "node_id": node.node_id,
                        "address": node.address,
                        "port": node.port,
                        "region": node.region
                    })
            
            return web.json_response({
                "status": "success",
                "message": "节点注册成功",
                "known_nodes": known_nodes,
                "timestamp": datetime.now().isoformat()
            })
            
        except Exception as e:
            logger.error(f"处理节点注册请求失败: {str(e)}")
            return web.json_response({"error": str(e)}, status=500)
    
    async def _handle_heartbeat(self, request):
        """处理心跳请求"""
        try:
            from aiohttp import web
            
            data = await request.json()
            node_id = data["node_id"]
            
            if node_id in self.nodes:
                self.nodes[node_id].last_seen = datetime.now()
                self.nodes[node_id].status = NodeStatus.ALIVE
                
                # 更新节点信息
                if "latency" in data:
                    self.nodes[node_id].latency = data["latency"]
                if "reliability" in data:
                    self.nodes[node_id].reliability = data["reliability"]
            
            self.stats["heartbeats_received"] += 1
            
            return web.json_response({
                "status": "success",
                "timestamp": datetime.now().isoformat()
            })
            
        except Exception as e:
            logger.error(f"处理心跳请求失败: {str(e)}")
            return web.json_response({"error": str(e)}, status=500)
    
    async def _handle_ping(self, request):
        """处理ping请求"""
        from aiohttp import web
        
        return web.json_response({
            "status": "pong",
            "node_id": self.node_id,
            "timestamp": datetime.now().isoformat()
        })
    
    async def _handle_get_stats(self, request):
        """处理获取统计信息请求"""
        from aiohttp import web
        
        uptime = datetime.now() - self.stats["start_time"]
        
        stats = {
            **self.stats,
            "node_id": self.node_id,
            "total_nodes": len(self.nodes),
            "alive_nodes": len([n for n in self.nodes.values() if n.status == NodeStatus.ALIVE]),
            "dht_entries": len(self.dht_table),
            "uptime_seconds": uptime.total_seconds()
        }
        
        return web.json_response(stats)
    
    async def _handle_dht_get(self, request):
        """处理DHT GET请求"""
        try:
            from aiohttp import web
            
            key = request.match_info['key']
            
            if key in self.dht_table:
                entry = self.dht_table[key]
                
                # 检查TTL
                if datetime.now() - entry.timestamp > timedelta(seconds=entry.ttl):
                    del self.dht_table[key]
                    return web.json_response({"error": "键已过期"}, status=404)
                
                return web.json_response({
                    "key": entry.key,
                    "value": entry.value,
                    "node_id": entry.node_id,
                    "timestamp": entry.timestamp.isoformat(),
                    "ttl": entry.ttl
                })
            else:
                # 尝试从其他节点获取
                value = await self._dht_get_from_peers(key)
                if value:
                    return web.json_response(value)
                
                return web.json_response({"error": "键不存在"}, status=404)
                
        except Exception as e:
            logger.error(f"处理DHT GET请求失败: {str(e)}")
            return web.json_response({"error": str(e)}, status=500)
    
    async def _handle_dht_put(self, request):
        """处理DHT PUT请求"""
        try:
            from aiohttp import web
            
            key = request.match_info['key']
            data = await request.json()
            
            value = data["value"]
            ttl = data.get("ttl", 3600)
            
            # 存储到本地DHT
            entry = DHTEntry(
                key=key,
                value=value,
                node_id=self.node_id,
                ttl=ttl
            )
            
            self.dht_table[key] = entry
            
            # 复制到其他节点
            await self._dht_replicate(key, entry)
            
            return web.json_response({
                "status": "success",
                "message": "键值对存储成功",
                "timestamp": datetime.now().isoformat()
            })
            
        except Exception as e:
            logger.error(f"处理DHT PUT请求失败: {str(e)}")
            return web.json_response({"error": str(e)}, status=500)
    
    async def _handle_dht_delete(self, request):
        """处理DHT DELETE请求"""
        try:
            from aiohttp import web
            
            key = request.match_info['key']
            
            if key in self.dht_table:
                del self.dht_table[key]
                
                # 从其他节点删除
                await self._dht_delete_from_peers(key)
                
                return web.json_response({
                    "status": "success",
                    "message": "键值对删除成功",
                    "timestamp": datetime.now().isoformat()
                })
            else:
                return web.json_response({"error": "键不存在"}, status=404)
                
        except Exception as e:
            logger.error(f"处理DHT DELETE请求失败: {str(e)}")
            return web.json_response({"error": str(e)}, status=500)
    
    def _validate_node_info(self, node_info: NodeInfo) -> bool:
        """验证节点信息"""
        if not node_info.node_id or not node_info.address or not node_info.port:
            return False
        
        if node_info.port < 1 or node_info.port > 65535:
            return False
        
        try:
            socket.inet_aton(node_info.address)
        except socket.error:
            return False
        
        return True
    
    async def _register_node(self, node_info: NodeInfo):
        """注册节点"""
        try:
            node_info.status = NodeStatus.ALIVE
            node_info.last_seen = datetime.now()
            
            # 测试连接
            latency = await self._ping_node(node_info.address, node_info.port)
            if latency >= 0:
                node_info.latency = latency
                node_info.status = NodeStatus.ALIVE
            else:
                node_info.status = NodeStatus.SUSPECT
            
            self.nodes[node_info.node_id] = node_info
            
            # 更新路由表
            await self._update_routing_table(node_info)
            
            self.stats["nodes_discovered"] += 1
            
            logger.info(f"注册节点: {node_info.node_id} ({node_info.address}:{node_info.port})")
            
        except Exception as e:
            logger.error(f"注册节点失败: {str(e)}")
            raise
    
    async def _ping_node(self, address: str, port: int) -> float:
        """ping节点"""
        try:
            start_time = time.time()
            
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=5)) as session:
                async with session.get(f"http://{address}:{port}/discovery/ping") as response:
                    if response.status == 200:
                        end_time = time.time()
                        return (end_time - start_time) * 1000  # 转换为毫秒
            
            return -1
            
        except Exception as e:
            logger.debug(f"ping节点失败: {address}:{port}, {str(e)}")
            return -1
    
    async def _bootstrap_discovery(self):
        """引导发现"""
        try:
            if not self.bootstrap_nodes:
                logger.warning("没有配置引导节点")
                return
            
            for address, port in self.bootstrap_nodes:
                try:
                    await self._discover_from_node(address, port)
                except Exception as e:
                    logger.warning(f"从引导节点发现失败: {address}:{port}, {str(e)}")
            
            logger.info(f"引导发现完成，发现了 {len(self.nodes)} 个节点")
            
        except Exception as e:
            logger.error(f"引导发现失败: {str(e)}")
    
    async def _discover_from_node(self, address: str, port: int):
        """从节点发现其他节点"""
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as session:
                # 注册自己到目标节点
                register_data = {
                    "node_id": self.node_id,
                    "address": self._get_local_ip(),
                    "port": self.listen_port,
                    "capabilities": ["discovery", "p2p"],
                    "region": "unknown",
                    "version": "1.0.0"
                }
                
                async with session.post(
                    f"http://{address}:{port}/discovery/register",
                    json=register_data
                ) as response:
                    if response.status == 200:
                        data = await response.json()
                        known_nodes = data.get("known_nodes", [])
                        
                        # 注册发现的节点
                        for node_data in known_nodes:
                            node_info = NodeInfo(
                                node_id=node_data["node_id"],
                                address=node_data["address"],
                                port=node_data["port"],
                                region=node_data.get("region", "unknown")
                            )
                            
                            if node_info.node_id not in self.nodes:
                                await self._register_node(node_info)
            
            self.stats["discovery_requests"] += 1
            
        except Exception as e:
            logger.debug(f"从节点发现失败: {address}:{port}, {str(e)}")
            raise
    
    def _get_local_ip(self) -> str:
        """获取本地IP地址"""
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            s.close()
            return ip
        except Exception:
            return "127.0.0.1"
    
    async def _update_routing_table(self, node_info: NodeInfo):
        """更新路由表"""
        try:
            # 基于节点ID的哈希值构建路由表
            node_hash = hashlib.sha256(node_info.node_id.encode()).hexdigest()
            prefix = node_hash[:4]  # 使用前4位作为前缀
            
            if prefix not in self.routing_table:
                self.routing_table[prefix] = []
            
            if node_info.node_id not in self.routing_table[prefix]:
                self.routing_table[prefix].append(node_info.node_id)
                
                # 限制每个前缀的节点数量
                if len(self.routing_table[prefix]) > 20:
                    self.routing_table[prefix] = self.routing_table[prefix][:20]
            
        except Exception as e:
            logger.error(f"更新路由表失败: {str(e)}")
    
    async def _discovery_loop(self):
        """发现循环"""
        while self.running:
            try:
                # 从已知节点发现新节点
                for node in list(self.nodes.values()):
                    if node.status == NodeStatus.ALIVE:
                        try:
                            await self._discover_from_node(node.address, node.port)
                        except Exception:
                            pass
                
                await asyncio.sleep(self.discovery_interval)
                
            except Exception as e:
                logger.error(f"发现循环失败: {str(e)}")
                await asyncio.sleep(self.discovery_interval)
    
    async def _heartbeat_loop(self):
        """心跳循环"""
        while self.running:
            try:
                # 向所有节点发送心跳
                for node_id, node in list(self.nodes.items()):
                    if node.status == NodeStatus.ALIVE:
                        await self._send_heartbeat(node)
                
                await asyncio.sleep(self.heartbeat_interval)
                
            except Exception as e:
                logger.error(f"心跳循环失败: {str(e)}")
                await asyncio.sleep(self.heartbeat_interval)
    
    async def _send_heartbeat(self, node: NodeInfo):
        """发送心跳"""
        try:
            heartbeat_data = {
                "node_id": self.node_id,
                "timestamp": datetime.now().isoformat(),
                "latency": node.latency,
                "reliability": node.reliability
            }
            
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=5)) as session:
                async with session.post(
                    f"http://{node.address}:{node.port}/discovery/heartbeat",
                    json=heartbeat_data
                ) as response:
                    if response.status == 200:
                        node.last_seen = datetime.now()
                        node.status = NodeStatus.ALIVE
                    else:
                        node.status = NodeStatus.SUSPECT
            
            self.stats["heartbeats_sent"] += 1
            
        except Exception as e:
            logger.debug(f"发送心跳失败: {node.node_id}, {str(e)}")
            node.status = NodeStatus.SUSPECT
    
    async def _maintenance_loop(self):
        """维护循环"""
        while self.running:
            try:
                await self._cleanup_dead_nodes()
                await self._cleanup_expired_dht_entries()
                await asyncio.sleep(60)  # 每分钟维护一次
                
            except Exception as e:
                logger.error(f"维护循环失败: {str(e)}")
                await asyncio.sleep(60)
    
    async def _cleanup_dead_nodes(self):
        """清理死节点"""
        try:
            current_time = datetime.now()
            dead_nodes = []
            
            for node_id, node in self.nodes.items():
                if current_time - node.last_seen > timedelta(seconds=self.node_timeout):
                    if node.status != NodeStatus.DEAD:
                        node.status = NodeStatus.DEAD
                        dead_nodes.append(node_id)
            
            # 移除死节点
            for node_id in dead_nodes:
                del self.nodes[node_id]
                self.stats["nodes_lost"] += 1
                logger.info(f"移除死节点: {node_id}")
                
                # 从路由表中移除
                for prefix, node_list in self.routing_table.items():
                    if node_id in node_list:
                        node_list.remove(node_id)
            
        except Exception as e:
            logger.error(f"清理死节点失败: {str(e)}")
    
    async def _cleanup_expired_dht_entries(self):
        """清理过期的DHT条目"""
        try:
            current_time = datetime.now()
            expired_keys = []
            
            for key, entry in self.dht_table.items():
                if current_time - entry.timestamp > timedelta(seconds=entry.ttl):
                    expired_keys.append(key)
            
            for key in expired_keys:
                del self.dht_table[key]
            
            if expired_keys:
                logger.info(f"清理了 {len(expired_keys)} 个过期DHT条目")
                
        except Exception as e:
            logger.error(f"清理过期DHT条目失败: {str(e)}")
    
    async def _dht_get_from_peers(self, key: str) -> Optional[Dict]:
        """从其他节点获取DHT值"""
        try:
            # 计算键的哈希值，找到负责的节点
            key_hash = hashlib.sha256(key.encode()).hexdigest()
            responsible_nodes = self._find_responsible_nodes(key_hash)
            
            for node_id in responsible_nodes:
                if node_id in self.nodes:
                    node = self.nodes[node_id]
                    try:
                        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=5)) as session:
                            async with session.get(f"http://{node.address}:{node.port}/dht/{key}") as response:
                                if response.status == 200:
                                    return await response.json()
                    except Exception:
                        continue
            
            return None
            
        except Exception as e:
            logger.error(f"从其他节点获取DHT值失败: {str(e)}")
            return None
    
    async def _dht_replicate(self, key: str, entry: DHTEntry):
        """复制DHT条目到其他节点"""
        try:
            key_hash = hashlib.sha256(key.encode()).hexdigest()
            responsible_nodes = self._find_responsible_nodes(key_hash)
            
            replicated_count = 0
            for node_id in responsible_nodes:
                if node_id != self.node_id and node_id in self.nodes:
                    node = self.nodes[node_id]
                    try:
                        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=5)) as session:
                            data = {
                                "value": entry.value,
                                "ttl": entry.ttl
                            }
                            async with session.put(f"http://{node.address}:{node.port}/dht/{key}", json=data) as response:
                                if response.status == 200:
                                    replicated_count += 1
                                    if replicated_count >= self.dht_replicas:
                                        break
                    except Exception:
                        continue
            
            logger.debug(f"DHT条目复制完成: {key}, 副本数: {replicated_count}")
            
        except Exception as e:
            logger.error(f"复制DHT条目失败: {str(e)}")
    
    async def _dht_delete_from_peers(self, key: str):
        """从其他节点删除DHT条目"""
        try:
            key_hash = hashlib.sha256(key.encode()).hexdigest()
            responsible_nodes = self._find_responsible_nodes(key_hash)
            
            for node_id in responsible_nodes:
                if node_id != self.node_id and node_id in self.nodes:
                    node = self.nodes[node_id]
                    try:
                        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=5)) as session:
                            async with session.delete(f"http://{node.address}:{node.port}/dht/{key}") as response:
                                pass  # 忽略响应状态
                    except Exception:
                        continue
            
        except Exception as e:
            logger.error(f"从其他节点删除DHT条目失败: {str(e)}")
    
    def _find_responsible_nodes(self, key_hash: str) -> List[str]:
        """找到负责指定键的节点"""
        try:
            # 使用一致性哈希算法
            prefix = key_hash[:4]
            
            if prefix in self.routing_table:
                return self.routing_table[prefix][:self.dht_replicas]
            
            # 如果没有精确匹配，找最接近的前缀
            closest_prefix = None
            min_distance = float('inf')
            
            for table_prefix in self.routing_table:
                distance = int(prefix, 16) ^ int(table_prefix, 16)
                if distance < min_distance:
                    min_distance = distance
                    closest_prefix = table_prefix
            
            if closest_prefix:
                return self.routing_table[closest_prefix][:self.dht_replicas]
            
            return []
            
        except Exception as e:
            logger.error(f"查找负责节点失败: {str(e)}")
            return []
    
    async def find_nodes(self, 
                        region: Optional[str] = None,
                        capability: Optional[str] = None,
                        limit: int = 10) -> List[NodeInfo]:
        """查找节点"""
        try:
            filtered_nodes = []
            
            for node in self.nodes.values():
                if node.status != NodeStatus.ALIVE:
                    continue
                
                if region and node.region != region:
                    continue
                
                if capability and capability not in node.capabilities:
                    continue
                
                filtered_nodes.append(node)
            
            # 按延迟排序
            filtered_nodes.sort(key=lambda x: x.latency)
            
            return filtered_nodes[:limit]
            
        except Exception as e:
            logger.error(f"查找节点失败: {str(e)}")
            return []
    
    async def get_node_info(self, node_id: str) -> Optional[NodeInfo]:
        """获取节点信息"""
        return self.nodes.get(node_id)
    
    def get_discovery_stats(self) -> Dict:
        """获取发现统计信息"""
        uptime = datetime.now() - self.stats["start_time"]
        
        return {
            **self.stats,
            "node_id": self.node_id,
            "total_nodes": len(self.nodes),
            "alive_nodes": len([n for n in self.nodes.values() if n.status == NodeStatus.ALIVE]),
            "suspect_nodes": len([n for n in self.nodes.values() if n.status == NodeStatus.SUSPECT]),
            "dead_nodes": len([n for n in self.nodes.values() if n.status == NodeStatus.DEAD]),
            "dht_entries": len(self.dht_table),
            "routing_table_size": len(self.routing_table),
            "uptime_seconds": uptime.total_seconds(),
            "average_latency": sum(n.latency for n in self.nodes.values()) / len(self.nodes) if self.nodes else 0,
            "bootstrap_nodes": len(self.bootstrap_nodes)
        }

if __name__ == "__main__":
    # 测试节点发现服务
    async def test_node_discovery():
        import sys
        
        node_id = sys.argv[1] if len(sys.argv) > 1 else "discovery-node-1"
        port = int(sys.argv[2]) if len(sys.argv) > 2 else 8080
        
        # 配置引导节点
        bootstrap_nodes = []
        if len(sys.argv) > 3:
            bootstrap_addr = sys.argv[3].split(':')
            bootstrap_nodes = [(bootstrap_addr[0], int(bootstrap_addr[1]))]
        
        discovery = NodeDiscovery(node_id, port)
        
        try:
            await discovery.start(bootstrap_nodes)
        except KeyboardInterrupt:
            logger.info("收到中断信号，停止节点发现服务")
            await discovery.stop()
    
    # 配置日志
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
    )
    
    asyncio.run(test_node_discovery())