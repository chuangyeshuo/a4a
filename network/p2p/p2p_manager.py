'''
Author: lucklidi@126.com
Date: 2025-09-21 10:06:32
LastEditTime: 2025-09-21 10:23:54
LastEditors: lucklidi@126.com
Description: 
Copyright (c) 2025 by lucklidi, All Rights Reserved. 
'''
"""
P2P网络管理器

实现类似迅雷网络的P2P资源调度特性：
- 节点发现和连接
- 数据分片传输
- 负载均衡
- 网络拓扑管理
"""

import asyncio
import logging
import json
import hashlib
import time
import socket
import struct
from typing import Dict, List, Optional, Set, Tuple
from datetime import datetime, timedelta
from dataclasses import dataclass
from enum import Enum
import aiohttp
import aiofiles
from cryptography.fernet import Fernet

logger = logging.getLogger(__name__)

class MessageType(Enum):
    """消息类型枚举"""
    PING = "ping"
    PONG = "pong"
    DISCOVER = "discover"
    ANNOUNCE = "announce"
    REQUEST_CHUNK = "request_chunk"
    CHUNK_DATA = "chunk_data"
    CHUNK_AVAILABLE = "chunk_available"
    NODE_INFO = "node_info"
    HEARTBEAT = "heartbeat"

@dataclass
class PeerNode:
    """P2P节点信息"""
    node_id: str
    address: str
    port: int
    last_seen: datetime
    latency: float = 0.0
    bandwidth: float = 0.0
    reliability: float = 1.0
    available_chunks: Set[str] = None
    
    def __post_init__(self):
        if self.available_chunks is None:
            self.available_chunks = set()

@dataclass
class ChunkInfo:
    """数据分片信息"""
    chunk_id: str
    file_id: str
    chunk_index: int
    size: int
    hash: str
    peers: Set[str] = None
    
    def __post_init__(self):
        if self.peers is None:
            self.peers = set()

class P2PManager:
    """P2P网络管理器类"""
    
    def __init__(self, node_id: str, listen_port: int = 9000):
        self.node_id = node_id
        self.listen_port = listen_port
        self.peers: Dict[str, PeerNode] = {}
        self.chunks: Dict[str, ChunkInfo] = {}
        self.local_chunks: Set[str] = set()
        
        # 网络配置
        self.max_peers = 50
        self.chunk_size = 256 * 1024  # 256KB
        self.heartbeat_interval = 30
        self.peer_timeout = 300  # 5分钟
        
        # 加密密钥
        self.encryption_key = Fernet.generate_key()
        self.cipher = Fernet(self.encryption_key)
        
        # 网络统计
        self.stats = {
            "bytes_sent": 0,
            "bytes_received": 0,
            "chunks_sent": 0,
            "chunks_received": 0,
            "connections": 0,
            "start_time": datetime.now()
        }
        
        # 服务器和客户端
        self.server = None
        self.running = False
        
        logger.info(f"P2P管理器初始化完成，节点ID: {node_id}, 监听端口: {listen_port}")
    
    async def start(self):
        """启动P2P网络服务"""
        try:
            self.running = True
            
            # 启动TCP服务器
            self.server = await asyncio.start_server(
                self._handle_connection,
                '0.0.0.0',
                self.listen_port
            )
            
            # 启动后台任务
            tasks = [
                asyncio.create_task(self._heartbeat_loop()),
                asyncio.create_task(self._peer_discovery_loop()),
                asyncio.create_task(self._cleanup_loop())
            ]
            
            logger.info(f"P2P网络服务启动成功，监听端口: {self.listen_port}")
            
            # 等待服务器启动
            async with self.server:
                await self.server.serve_forever()
                
        except Exception as e:
            logger.error(f"启动P2P网络服务失败: {str(e)}")
            raise
    
    async def stop(self):
        """停止P2P网络服务"""
        try:
            self.running = False
            
            if self.server:
                self.server.close()
                await self.server.wait_closed()
            
            logger.info("P2P网络服务已停止")
            
        except Exception as e:
            logger.error(f"停止P2P网络服务失败: {str(e)}")
    
    async def _handle_connection(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        """处理连接"""
        peer_addr = writer.get_extra_info('peername')
        logger.debug(f"新连接: {peer_addr}")
        
        try:
            self.stats["connections"] += 1
            
            while self.running:
                # 读取消息长度
                length_data = await reader.read(4)
                if not length_data:
                    break
                
                message_length = struct.unpack('!I', length_data)[0]
                if message_length > 1024 * 1024:  # 1MB限制
                    logger.warning(f"消息过大: {message_length}")
                    break
                
                # 读取消息内容
                message_data = await reader.read(message_length)
                if len(message_data) != message_length:
                    break
                
                self.stats["bytes_received"] += len(message_data)
                
                # 解密和解析消息
                try:
                    decrypted_data = self.cipher.decrypt(message_data)
                    message = json.loads(decrypted_data.decode())
                    
                    # 处理消息
                    response = await self._process_message(message, peer_addr)
                    
                    if response:
                        await self._send_message(writer, response)
                        
                except Exception as e:
                    logger.error(f"处理消息失败: {str(e)}")
                    break
                    
        except Exception as e:
            logger.error(f"连接处理失败: {str(e)}")
        finally:
            writer.close()
            await writer.wait_closed()
            logger.debug(f"连接关闭: {peer_addr}")
    
    async def _send_message(self, writer: asyncio.StreamWriter, message: Dict):
        """发送消息"""
        try:
            # 序列化和加密消息
            message_json = json.dumps(message).encode()
            encrypted_data = self.cipher.encrypt(message_json)
            
            # 发送消息长度和内容
            length_data = struct.pack('!I', len(encrypted_data))
            writer.write(length_data + encrypted_data)
            await writer.drain()
            
            self.stats["bytes_sent"] += len(encrypted_data)
            
        except Exception as e:
            logger.error(f"发送消息失败: {str(e)}")
    
    async def _process_message(self, message: Dict, peer_addr: Tuple) -> Optional[Dict]:
        """处理收到的消息"""
        try:
            msg_type = MessageType(message.get("type"))
            sender_id = message.get("sender_id")
            
            if msg_type == MessageType.PING:
                return await self._handle_ping(message, peer_addr)
            elif msg_type == MessageType.PONG:
                return await self._handle_pong(message, peer_addr)
            elif msg_type == MessageType.DISCOVER:
                return await self._handle_discover(message, peer_addr)
            elif msg_type == MessageType.ANNOUNCE:
                return await self._handle_announce(message, peer_addr)
            elif msg_type == MessageType.REQUEST_CHUNK:
                return await self._handle_request_chunk(message, peer_addr)
            elif msg_type == MessageType.CHUNK_DATA:
                return await self._handle_chunk_data(message, peer_addr)
            elif msg_type == MessageType.CHUNK_AVAILABLE:
                return await self._handle_chunk_available(message, peer_addr)
            elif msg_type == MessageType.NODE_INFO:
                return await self._handle_node_info(message, peer_addr)
            elif msg_type == MessageType.HEARTBEAT:
                return await self._handle_heartbeat(message, peer_addr)
            
            return None
            
        except Exception as e:
            logger.error(f"处理消息失败: {str(e)}")
            return None
    
    async def _handle_ping(self, message: Dict, peer_addr: Tuple) -> Dict:
        """处理PING消息"""
        return {
            "type": MessageType.PONG.value,
            "sender_id": self.node_id,
            "timestamp": time.time(),
            "ping_timestamp": message.get("timestamp")
        }
    
    async def _handle_pong(self, message: Dict, peer_addr: Tuple) -> Optional[Dict]:
        """处理PONG消息"""
        ping_timestamp = message.get("ping_timestamp")
        if ping_timestamp:
            latency = time.time() - ping_timestamp
            sender_id = message.get("sender_id")
            
            if sender_id in self.peers:
                self.peers[sender_id].latency = latency
                self.peers[sender_id].last_seen = datetime.now()
        
        return None
    
    async def _handle_discover(self, message: Dict, peer_addr: Tuple) -> Dict:
        """处理节点发现消息"""
        sender_id = message.get("sender_id")
        
        # 添加新节点
        if sender_id and sender_id != self.node_id:
            await self._add_peer(sender_id, peer_addr[0], message.get("port", 9000))
        
        # 返回已知节点列表
        peer_list = []
        for peer_id, peer in self.peers.items():
            if peer_id != sender_id:
                peer_list.append({
                    "node_id": peer_id,
                    "address": peer.address,
                    "port": peer.port
                })
        
        return {
            "type": MessageType.ANNOUNCE.value,
            "sender_id": self.node_id,
            "peers": peer_list[:10]  # 最多返回10个节点
        }
    
    async def _handle_announce(self, message: Dict, peer_addr: Tuple) -> Optional[Dict]:
        """处理节点公告消息"""
        peers = message.get("peers", [])
        
        for peer_info in peers:
            node_id = peer_info.get("node_id")
            address = peer_info.get("address")
            port = peer_info.get("port", 9000)
            
            if node_id and node_id != self.node_id:
                await self._add_peer(node_id, address, port)
        
        return None
    
    async def _handle_request_chunk(self, message: Dict, peer_addr: Tuple) -> Optional[Dict]:
        """处理分片请求消息"""
        chunk_id = message.get("chunk_id")
        
        if chunk_id in self.local_chunks:
            # 读取分片数据
            chunk_data = await self._read_chunk_data(chunk_id)
            if chunk_data:
                self.stats["chunks_sent"] += 1
                return {
                    "type": MessageType.CHUNK_DATA.value,
                    "sender_id": self.node_id,
                    "chunk_id": chunk_id,
                    "data": chunk_data.hex()  # 转换为十六进制字符串
                }
        
        return None
    
    async def _handle_chunk_data(self, message: Dict, peer_addr: Tuple) -> Optional[Dict]:
        """处理分片数据消息"""
        chunk_id = message.get("chunk_id")
        data_hex = message.get("data")
        
        if chunk_id and data_hex:
            try:
                chunk_data = bytes.fromhex(data_hex)
                await self._save_chunk_data(chunk_id, chunk_data)
                self.local_chunks.add(chunk_id)
                self.stats["chunks_received"] += 1
                
                logger.debug(f"接收分片成功: {chunk_id}")
                
            except Exception as e:
                logger.error(f"保存分片数据失败: {str(e)}")
        
        return None
    
    async def _handle_chunk_available(self, message: Dict, peer_addr: Tuple) -> Optional[Dict]:
        """处理分片可用性消息"""
        sender_id = message.get("sender_id")
        chunk_ids = message.get("chunk_ids", [])
        
        if sender_id in self.peers:
            self.peers[sender_id].available_chunks.update(chunk_ids)
            
            # 更新分片信息
            for chunk_id in chunk_ids:
                if chunk_id in self.chunks:
                    self.chunks[chunk_id].peers.add(sender_id)
        
        return None
    
    async def _handle_node_info(self, message: Dict, peer_addr: Tuple) -> Optional[Dict]:
        """处理节点信息消息"""
        sender_id = message.get("sender_id")
        
        if sender_id in self.peers:
            peer = self.peers[sender_id]
            peer.bandwidth = message.get("bandwidth", 0)
            peer.reliability = message.get("reliability", 1.0)
            peer.last_seen = datetime.now()
        
        return None
    
    async def _handle_heartbeat(self, message: Dict, peer_addr: Tuple) -> Optional[Dict]:
        """处理心跳消息"""
        sender_id = message.get("sender_id")
        
        if sender_id in self.peers:
            self.peers[sender_id].last_seen = datetime.now()
        
        return None
    
    async def _add_peer(self, node_id: str, address: str, port: int):
        """添加节点"""
        if node_id not in self.peers and len(self.peers) < self.max_peers:
            peer = PeerNode(
                node_id=node_id,
                address=address,
                port=port,
                last_seen=datetime.now()
            )
            self.peers[node_id] = peer
            
            logger.info(f"添加P2P节点: {node_id} ({address}:{port})")
            
            # 测试连接延迟
            await self._ping_peer(node_id)
    
    async def _ping_peer(self, node_id: str) -> bool:
        """ping节点"""
        if node_id not in self.peers:
            return False
        
        peer = self.peers[node_id]
        
        try:
            reader, writer = await asyncio.wait_for(
                asyncio.open_connection(peer.address, peer.port),
                timeout=5.0
            )
            
            ping_message = {
                "type": MessageType.PING.value,
                "sender_id": self.node_id,
                "timestamp": time.time()
            }
            
            await self._send_message(writer, ping_message)
            
            writer.close()
            await writer.wait_closed()
            
            return True
            
        except Exception as e:
            logger.warning(f"ping节点失败: {node_id}, {str(e)}")
            return False
    
    async def _heartbeat_loop(self):
        """心跳循环"""
        while self.running:
            try:
                # 向所有节点发送心跳
                for node_id in list(self.peers.keys()):
                    await self._send_heartbeat(node_id)
                
                await asyncio.sleep(self.heartbeat_interval)
                
            except Exception as e:
                logger.error(f"心跳循环失败: {str(e)}")
                await asyncio.sleep(self.heartbeat_interval)
    
    async def _send_heartbeat(self, node_id: str):
        """发送心跳"""
        if node_id not in self.peers:
            return
        
        peer = self.peers[node_id]
        
        try:
            reader, writer = await asyncio.wait_for(
                asyncio.open_connection(peer.address, peer.port),
                timeout=5.0
            )
            
            heartbeat_message = {
                "type": MessageType.HEARTBEAT.value,
                "sender_id": self.node_id,
                "timestamp": time.time()
            }
            
            await self._send_message(writer, heartbeat_message)
            
            writer.close()
            await writer.wait_closed()
            
        except Exception as e:
            logger.debug(f"发送心跳失败: {node_id}, {str(e)}")
    
    async def _peer_discovery_loop(self):
        """节点发现循环"""
        while self.running:
            try:
                # 如果节点数量不足，进行节点发现
                if len(self.peers) < self.max_peers // 2:
                    await self._discover_peers()
                
                await asyncio.sleep(60)  # 每分钟发现一次
                
            except Exception as e:
                logger.error(f"节点发现循环失败: {str(e)}")
                await asyncio.sleep(60)
    
    async def _discover_peers(self):
        """发现节点"""
        # 向已知节点请求更多节点
        for node_id in list(self.peers.keys()):
            try:
                await self._request_peers(node_id)
            except Exception as e:
                logger.debug(f"请求节点失败: {node_id}, {str(e)}")
    
    async def _request_peers(self, node_id: str):
        """请求节点列表"""
        if node_id not in self.peers:
            return
        
        peer = self.peers[node_id]
        
        try:
            reader, writer = await asyncio.wait_for(
                asyncio.open_connection(peer.address, peer.port),
                timeout=5.0
            )
            
            discover_message = {
                "type": MessageType.DISCOVER.value,
                "sender_id": self.node_id,
                "port": self.listen_port
            }
            
            await self._send_message(writer, discover_message)
            
            writer.close()
            await writer.wait_closed()
            
        except Exception as e:
            logger.debug(f"请求节点列表失败: {node_id}, {str(e)}")
    
    async def _cleanup_loop(self):
        """清理循环"""
        while self.running:
            try:
                await self._cleanup_inactive_peers()
                await asyncio.sleep(60)  # 每分钟清理一次
                
            except Exception as e:
                logger.error(f"清理循环失败: {str(e)}")
                await asyncio.sleep(60)
    
    async def _cleanup_inactive_peers(self):
        """清理不活跃的节点"""
        current_time = datetime.now()
        inactive_peers = []
        
        for node_id, peer in self.peers.items():
            if current_time - peer.last_seen > timedelta(seconds=self.peer_timeout):
                inactive_peers.append(node_id)
        
        for node_id in inactive_peers:
            del self.peers[node_id]
            logger.info(f"移除不活跃节点: {node_id}")
    
    async def download_file(self, file_id: str, chunks: List[str]) -> bool:
        """下载文件"""
        try:
            logger.info(f"开始下载文件: {file_id}, 分片数: {len(chunks)}")
            
            # 查找拥有分片的节点
            chunk_peers = {}
            for chunk_id in chunks:
                chunk_peers[chunk_id] = []
                for node_id, peer in self.peers.items():
                    if chunk_id in peer.available_chunks:
                        chunk_peers[chunk_id].append(node_id)
            
            # 并行下载分片
            download_tasks = []
            for chunk_id in chunks:
                if chunk_peers[chunk_id]:
                    task = asyncio.create_task(
                        self._download_chunk(chunk_id, chunk_peers[chunk_id])
                    )
                    download_tasks.append(task)
            
            # 等待所有分片下载完成
            results = await asyncio.gather(*download_tasks, return_exceptions=True)
            
            success_count = sum(1 for result in results if result is True)
            
            if success_count == len(chunks):
                logger.info(f"文件下载成功: {file_id}")
                return True
            else:
                logger.error(f"文件下载失败: {file_id}, 成功分片: {success_count}/{len(chunks)}")
                return False
                
        except Exception as e:
            logger.error(f"下载文件失败: {str(e)}")
            return False
    
    async def _download_chunk(self, chunk_id: str, peer_nodes: List[str]) -> bool:
        """下载分片"""
        # 按延迟排序节点
        sorted_peers = sorted(
            [(node_id, self.peers[node_id]) for node_id in peer_nodes if node_id in self.peers],
            key=lambda x: x[1].latency
        )
        
        for node_id, peer in sorted_peers:
            try:
                reader, writer = await asyncio.wait_for(
                    asyncio.open_connection(peer.address, peer.port),
                    timeout=10.0
                )
                
                request_message = {
                    "type": MessageType.REQUEST_CHUNK.value,
                    "sender_id": self.node_id,
                    "chunk_id": chunk_id
                }
                
                await self._send_message(writer, request_message)
                
                writer.close()
                await writer.wait_closed()
                
                # 等待分片数据（通过其他连接接收）
                # 这里简化处理，实际应该有更复杂的协调机制
                await asyncio.sleep(1)
                
                if chunk_id in self.local_chunks:
                    return True
                    
            except Exception as e:
                logger.debug(f"从节点 {node_id} 下载分片 {chunk_id} 失败: {str(e)}")
                continue
        
        return False
    
    async def _read_chunk_data(self, chunk_id: str) -> Optional[bytes]:
        """读取分片数据"""
        try:
            chunk_path = f"/tmp/chunks/{chunk_id}"
            async with aiofiles.open(chunk_path, 'rb') as f:
                return await f.read()
        except Exception as e:
            logger.error(f"读取分片数据失败: {str(e)}")
            return None
    
    async def _save_chunk_data(self, chunk_id: str, data: bytes):
        """保存分片数据"""
        try:
            chunk_dir = "/tmp/chunks"
            os.makedirs(chunk_dir, exist_ok=True)
            
            chunk_path = f"{chunk_dir}/{chunk_id}"
            async with aiofiles.open(chunk_path, 'wb') as f:
                await f.write(data)
                
        except Exception as e:
            logger.error(f"保存分片数据失败: {str(e)}")
            raise
    
    async def announce_chunks(self, chunk_ids: List[str]):
        """公告拥有的分片"""
        self.local_chunks.update(chunk_ids)
        
        # 向所有节点公告
        for node_id in list(self.peers.keys()):
            try:
                await self._announce_chunks_to_peer(node_id, chunk_ids)
            except Exception as e:
                logger.debug(f"向节点 {node_id} 公告分片失败: {str(e)}")
    
    async def _announce_chunks_to_peer(self, node_id: str, chunk_ids: List[str]):
        """向节点公告分片"""
        if node_id not in self.peers:
            return
        
        peer = self.peers[node_id]
        
        try:
            reader, writer = await asyncio.wait_for(
                asyncio.open_connection(peer.address, peer.port),
                timeout=5.0
            )
            
            announce_message = {
                "type": MessageType.CHUNK_AVAILABLE.value,
                "sender_id": self.node_id,
                "chunk_ids": chunk_ids
            }
            
            await self._send_message(writer, announce_message)
            
            writer.close()
            await writer.wait_closed()
            
        except Exception as e:
            logger.debug(f"向节点公告分片失败: {node_id}, {str(e)}")
    
    def get_network_stats(self) -> Dict:
        """获取网络统计信息"""
        uptime = datetime.now() - self.stats["start_time"]
        
        return {
            "node_id": self.node_id,
            "peer_count": len(self.peers),
            "local_chunks": len(self.local_chunks),
            "bytes_sent": self.stats["bytes_sent"],
            "bytes_received": self.stats["bytes_received"],
            "chunks_sent": self.stats["chunks_sent"],
            "chunks_received": self.stats["chunks_received"],
            "connections": self.stats["connections"],
            "uptime_seconds": uptime.total_seconds(),
            "average_latency": sum(peer.latency for peer in self.peers.values()) / len(self.peers) if self.peers else 0
        }
    
    def get_peer_list(self) -> List[Dict]:
        """获取节点列表"""
        peer_list = []
        for node_id, peer in self.peers.items():
            peer_list.append({
                "node_id": node_id,
                "address": peer.address,
                "port": peer.port,
                "latency": peer.latency,
                "bandwidth": peer.bandwidth,
                "reliability": peer.reliability,
                "last_seen": peer.last_seen.isoformat(),
                "chunk_count": len(peer.available_chunks)
            })
        
        return peer_list

if __name__ == "__main__":
    # 测试P2P管理器
    async def test_p2p_manager():
        import sys
        
        node_id = sys.argv[1] if len(sys.argv) > 1 else "test-node-1"
        port = int(sys.argv[2]) if len(sys.argv) > 2 else 9000
        
        manager = P2PManager(node_id, port)
        
        try:
            await manager.start()
        except KeyboardInterrupt:
            logger.info("收到中断信号，停止P2P管理器")
            await manager.stop()
    
    # 配置日志
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
    )
    
    asyncio.run(test_p2p_manager())