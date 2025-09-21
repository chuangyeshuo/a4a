"""
节点控制器模块

负责管理Worker节点的生命周期：
- 节点注册和认证
- 节点状态监控
- 节点资源管理
- 节点故障处理
"""

import asyncio
import logging
from typing import Dict, List, Optional
from datetime import datetime, timedelta
import json
import ssl
import hashlib

from kubernetes import client, config
import redis
import psutil
from cryptography import x509
from cryptography.x509.oid import NameOID
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa

logger = logging.getLogger(__name__)

class NodeController:
    """节点控制器类"""
    
    def __init__(self):
        # 初始化K8s客户端
        try:
            config.load_incluster_config()
        except:
            config.load_kube_config()
        
        self.k8s_client = client.ApiClient()
        self.core_v1 = client.CoreV1Api()
        
        # 初始化Redis连接
        self.redis_client = redis.Redis(host='localhost', port=6379, db=0)
        
        # 节点状态检查间隔
        self.heartbeat_timeout = 300  # 5分钟
        self.health_check_interval = 60  # 1分钟
        
        # 启动后台任务
        asyncio.create_task(self._start_health_monitor())
        
        logger.info("节点控制器初始化完成")
    
    async def register_node(self, node_info: Dict) -> Dict:
        """
        注册新的Worker节点
        
        Args:
            node_info: 节点信息字典
            
        Returns:
            注册结果，包含节点ID和证书
        """
        try:
            # 验证节点信息
            if not self._validate_node_info(node_info):
                raise ValueError("节点信息验证失败")
            
            # 生成节点ID
            node_id = self._generate_node_id(node_info)
            
            # 检查节点是否已存在
            existing_node = await self.get_node_info(node_id)
            if existing_node:
                logger.warning(f"节点已存在: {node_id}")
                return {"status": "already_exists", "node_id": node_id}
            
            # 生成节点证书
            cert_data = self._generate_node_certificate(node_id, node_info)
            
            # 创建节点记录
            node_record = {
                "node_id": node_id,
                "node_name": node_info.get("hostname", node_id),
                "ip_address": node_info.get("ip_address"),
                "status": "Pending",
                "resources": node_info.get("resources", {}),
                "labels": self._generate_node_labels(node_info),
                "created_at": datetime.now().isoformat(),
                "last_heartbeat": datetime.now().isoformat(),
                "certificate": cert_data["certificate"],
                "private_key": cert_data["private_key"]
            }
            
            # 保存到Redis
            await self._save_node_record(node_id, node_record)
            
            # 创建K8s Node对象
            await self._create_k8s_node(node_record)
            
            logger.info(f"节点注册成功: {node_id}")
            
            return {
                "status": "success",
                "node_id": node_id,
                "certificate": cert_data["certificate"],
                "private_key": cert_data["private_key"],
                "ca_certificate": self._get_ca_certificate()
            }
            
        except Exception as e:
            logger.error(f"节点注册失败: {str(e)}")
            return {"status": "error", "message": str(e)}
    
    async def update_node_heartbeat(self, node_id: str, metrics: Dict) -> bool:
        """
        更新节点心跳和指标
        
        Args:
            node_id: 节点ID
            metrics: 节点指标数据
            
        Returns:
            更新是否成功
        """
        try:
            # 获取节点记录
            node_record = await self._get_node_record(node_id)
            if not node_record:
                logger.warning(f"节点不存在: {node_id}")
                return False
            
            # 更新心跳时间
            node_record["last_heartbeat"] = datetime.now().isoformat()
            node_record["status"] = "Ready"
            
            # 更新资源指标
            if metrics:
                node_record["current_metrics"] = {
                    "cpu_usage": metrics.get("cpu_usage", 0),
                    "memory_usage": metrics.get("memory_usage", 0),
                    "gpu_memory_usage": metrics.get("gpu_memory_usage", 0),
                    "disk_usage": metrics.get("disk_usage", 0),
                    "network_rx": metrics.get("network_rx", 0),
                    "network_tx": metrics.get("network_tx", 0),
                    "timestamp": datetime.now().isoformat()
                }
                
                # 保存指标到时序数据
                await self._save_node_metrics(node_id, metrics)
            
            # 保存更新的记录
            await self._save_node_record(node_id, node_record)
            
            # 更新K8s Node状态
            await self._update_k8s_node_status(node_id, "Ready")
            
            return True
            
        except Exception as e:
            logger.error(f"更新节点心跳失败: {str(e)}")
            return False
    
    async def list_nodes(self, status_filter: Optional[str] = None) -> List[Dict]:
        """
        获取节点列表
        
        Args:
            status_filter: 状态过滤器
            
        Returns:
            节点列表
        """
        try:
            # 从Redis获取所有节点
            node_keys = self.redis_client.keys("node:*")
            nodes = []
            
            for key in node_keys:
                node_data = self.redis_client.get(key)
                if node_data:
                    node_record = json.loads(node_data)
                    
                    # 应用状态过滤
                    if status_filter and node_record.get("status") != status_filter:
                        continue
                    
                    # 检查节点是否在线
                    await self._check_node_online_status(node_record)
                    
                    # 移除敏感信息
                    safe_record = {k: v for k, v in node_record.items() 
                                 if k not in ["certificate", "private_key"]}
                    
                    nodes.append(safe_record)
            
            # 按创建时间排序
            nodes.sort(key=lambda x: x.get("created_at", ""))
            
            return nodes
            
        except Exception as e:
            logger.error(f"获取节点列表失败: {str(e)}")
            return []
    
    async def get_node_info(self, node_id: str) -> Optional[Dict]:
        """
        获取节点详细信息
        
        Args:
            node_id: 节点ID
            
        Returns:
            节点信息字典
        """
        try:
            node_record = await self._get_node_record(node_id)
            if not node_record:
                return None
            
            # 检查节点在线状态
            await self._check_node_online_status(node_record)
            
            # 获取节点历史指标
            historical_metrics = await self._get_node_historical_metrics(node_id)
            node_record["historical_metrics"] = historical_metrics
            
            # 获取节点运行的任务
            running_tasks = await self._get_node_running_tasks(node_id)
            node_record["running_tasks"] = running_tasks
            
            # 移除敏感信息
            safe_record = {k: v for k, v in node_record.items() 
                         if k not in ["certificate", "private_key"]}
            
            return safe_record
            
        except Exception as e:
            logger.error(f"获取节点信息失败: {str(e)}")
            return None
    
    async def remove_node(self, node_id: str, force: bool = False) -> bool:
        """
        移除节点
        
        Args:
            node_id: 节点ID
            force: 是否强制移除
            
        Returns:
            移除是否成功
        """
        try:
            # 获取节点记录
            node_record = await self._get_node_record(node_id)
            if not node_record:
                logger.warning(f"节点不存在: {node_id}")
                return False
            
            # 检查节点是否有运行中的任务
            if not force:
                running_tasks = await self._get_node_running_tasks(node_id)
                if running_tasks:
                    logger.warning(f"节点有运行中的任务，无法移除: {node_id}")
                    return False
            
            # 标记节点为下线状态
            node_record["status"] = "Terminating"
            await self._save_node_record(node_id, node_record)
            
            # 驱逐节点上的所有Pod
            await self._evict_node_pods(node_id)
            
            # 从K8s删除Node对象
            await self._delete_k8s_node(node_id)
            
            # 从Redis删除节点记录
            self.redis_client.delete(f"node:{node_id}")
            
            # 清理相关数据
            await self._cleanup_node_data(node_id)
            
            logger.info(f"节点移除成功: {node_id}")
            return True
            
        except Exception as e:
            logger.error(f"移除节点失败: {str(e)}")
            return False
    
    async def _start_health_monitor(self):
        """启动节点健康监控"""
        while True:
            try:
                await self._check_all_nodes_health()
                await asyncio.sleep(self.health_check_interval)
            except Exception as e:
                logger.error(f"健康监控异常: {str(e)}")
                await asyncio.sleep(self.health_check_interval)
    
    async def _check_all_nodes_health(self):
        """检查所有节点健康状态"""
        try:
            nodes = await self.list_nodes()
            
            for node in nodes:
                node_id = node["node_id"]
                last_heartbeat = datetime.fromisoformat(node["last_heartbeat"])
                
                # 检查心跳超时
                if datetime.now() - last_heartbeat > timedelta(seconds=self.heartbeat_timeout):
                    logger.warning(f"节点心跳超时: {node_id}")
                    await self._handle_node_timeout(node_id)
                
        except Exception as e:
            logger.error(f"检查节点健康状态失败: {str(e)}")
    
    async def _handle_node_timeout(self, node_id: str):
        """处理节点超时"""
        try:
            # 更新节点状态为NotReady
            await self._update_k8s_node_status(node_id, "NotReady")
            
            # 获取节点记录并更新状态
            node_record = await self._get_node_record(node_id)
            if node_record:
                node_record["status"] = "NotReady"
                node_record["last_timeout"] = datetime.now().isoformat()
                await self._save_node_record(node_id, node_record)
            
            # 驱逐节点上的任务
            await self._evict_node_pods(node_id)
            
            logger.info(f"节点超时处理完成: {node_id}")
            
        except Exception as e:
            logger.error(f"处理节点超时失败: {str(e)}")
    
    def _validate_node_info(self, node_info: Dict) -> bool:
        """验证节点信息"""
        required_fields = ["hostname", "ip_address", "resources"]
        
        for field in required_fields:
            if field not in node_info:
                logger.error(f"缺少必需字段: {field}")
                return False
        
        # 验证资源信息
        resources = node_info.get("resources", {})
        if not isinstance(resources, dict):
            logger.error("资源信息格式错误")
            return False
        
        return True
    
    def _generate_node_id(self, node_info: Dict) -> str:
        """生成节点ID"""
        # 基于主机名和IP地址生成唯一ID
        unique_string = f"{node_info['hostname']}-{node_info['ip_address']}"
        return hashlib.sha256(unique_string.encode()).hexdigest()[:16]
    
    def _generate_node_labels(self, node_info: Dict) -> Dict:
        """生成节点标签"""
        labels = {
            "node-type": "worker",
            "deployment": "distributed-ai"
        }
        
        # 添加硬件标签
        resources = node_info.get("resources", {})
        if resources.get("gpu_count", 0) > 0:
            labels["hardware"] = "gpu"
            gpu_type = resources.get("gpu_type", "unknown")
            labels[f"gpu-{gpu_type}"] = "true"
        else:
            labels["hardware"] = "cpu"
        
        # 添加区域标签
        if "region" in node_info:
            labels["region"] = node_info["region"]
        
        # 添加操作系统标签
        if "os" in node_info:
            labels["os"] = node_info["os"]
        
        return labels
    
    def _generate_node_certificate(self, node_id: str, node_info: Dict) -> Dict:
        """生成节点证书"""
        try:
            # 生成私钥
            private_key = rsa.generate_private_key(
                public_exponent=65537,
                key_size=2048
            )
            
            # 创建证书
            subject = x509.Name([
                x509.NameAttribute(NameOID.COUNTRY_NAME, "CN"),
                x509.NameAttribute(NameOID.STATE_OR_PROVINCE_NAME, "Shanghai"),
                x509.NameAttribute(NameOID.LOCALITY_NAME, "Shanghai"),
                x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Distributed AI"),
                x509.NameAttribute(NameOID.COMMON_NAME, node_id),
            ])
            
            cert = x509.CertificateBuilder().subject_name(
                subject
            ).issuer_name(
                subject  # 自签名
            ).public_key(
                private_key.public_key()
            ).serial_number(
                x509.random_serial_number()
            ).not_valid_before(
                datetime.utcnow()
            ).not_valid_after(
                datetime.utcnow() + timedelta(days=365)
            ).add_extension(
                x509.SubjectAlternativeName([
                    x509.DNSName(node_info.get("hostname", node_id)),
                    x509.IPAddress(node_info.get("ip_address", "127.0.0.1")),
                ]),
                critical=False,
            ).sign(private_key, hashes.SHA256())
            
            # 序列化证书和私钥
            cert_pem = cert.public_bytes(serialization.Encoding.PEM)
            key_pem = private_key.private_bytes(
                encoding=serialization.Encoding.PEM,
                format=serialization.PrivateFormat.PKCS8,
                encryption_algorithm=serialization.NoEncryption()
            )
            
            return {
                "certificate": cert_pem.decode(),
                "private_key": key_pem.decode()
            }
            
        except Exception as e:
            logger.error(f"生成节点证书失败: {str(e)}")
            raise
    
    def _get_ca_certificate(self) -> str:
        """获取CA证书"""
        try:
            # 从Kubernetes Secret获取CA证书
            ca_cert_path = os.getenv('CA_CERT_PATH', '/app/certs/ca.pem')
            
            if os.path.exists(ca_cert_path):
                with open(ca_cert_path, 'r') as f:
                    ca_cert = f.read()
                return ca_cert
            else:
                # 如果文件不存在，尝试从环境变量获取
                ca_cert = os.getenv('CA_CERTIFICATE')
                if ca_cert:
                    return ca_cert
                
                # 生成临时自签名CA证书（仅用于开发环境）
                logger.warning("未找到CA证书，生成临时自签名证书（仅用于开发）")
                return self._generate_temp_ca_certificate()
                
        except Exception as e:
            logger.error(f"获取CA证书失败: {e}")
            # 返回临时证书
            return self._generate_temp_ca_certificate()
    
    def _generate_temp_ca_certificate(self) -> str:
        """生成临时CA证书（仅用于开发环境）"""
        try:
            from cryptography import x509
            from cryptography.x509.oid import NameOID
            from cryptography.hazmat.primitives import hashes, serialization
            from cryptography.hazmat.primitives.asymmetric import rsa
            from datetime import datetime, timedelta
            
            # 生成私钥
            private_key = rsa.generate_private_key(
                public_exponent=65537,
                key_size=2048,
            )
            
            # 创建证书主题
            subject = issuer = x509.Name([
                x509.NameAttribute(NameOID.COUNTRY_NAME, "CN"),
                x509.NameAttribute(NameOID.STATE_OR_PROVINCE_NAME, "Beijing"),
                x509.NameAttribute(NameOID.LOCALITY_NAME, "Beijing"),
                x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Distributed AI Platform"),
                x509.NameAttribute(NameOID.COMMON_NAME, "Distributed AI CA"),
            ])
            
            # 创建证书
            cert = x509.CertificateBuilder().subject_name(
                subject
            ).issuer_name(
                issuer
            ).public_key(
                private_key.public_key()
            ).serial_number(
                x509.random_serial_number()
            ).not_valid_before(
                datetime.utcnow()
            ).not_valid_after(
                datetime.utcnow() + timedelta(days=365)
            ).add_extension(
                x509.SubjectAlternativeName([
                    x509.DNSName("localhost"),
                    x509.DNSName("distributed-ai-ca"),
                ]),
                critical=False,
            ).add_extension(
                x509.BasicConstraints(ca=True, path_length=None),
                critical=True,
            ).sign(private_key, hashes.SHA256())
            
            # 序列化证书
            cert_pem = cert.public_bytes(serialization.Encoding.PEM)
            return cert_pem.decode('utf-8')
            
        except Exception as e:
            logger.error(f"生成临时CA证书失败: {e}")
            # 返回占位符证书
            return """-----BEGIN CERTIFICATE-----
MIIDXTCCAkWgAwIBAgIJAKoK/heBjcOuMA0GCSqGSIb3DQEBCwUAMEUxCzAJBgNV
BAYTAkNOMRAwDgYDVQQIDAdCZWlqaW5nMRAwDgYDVQQHDAdCZWlqaW5nMRIwEAYD
VQQKDAlEaXN0cmlidXRlZCBBSSBQbGF0Zm9ybTAeFw0yNDAxMDEwMDAwMDBaFw0y
NTAxMDEwMDAwMDBaMEUxCzAJBgNVBAYTAkNOMRAwDgYDVQQIDAdCZWlqaW5nMRAw
DgYDVQQHDAdCZWlqaW5nMRIwEAYDVQQKDAlEaXN0cmlidXRlZCBBSSBQbGF0Zm9y
bTCCASIwDQYJKoZIhvcNAQEBBQADggEPADCCAQoCggEBAL8+K2hSuFpn5eR4Vzj0
UwXoAKLDD3N1NoBCrgjhLpinsfz2WWCQX9j6cqAz9wuaRiUBvoqZ33I6uEAw+A==
-----END CERTIFICATE-----"""
    
    async def _save_node_record(self, node_id: str, node_record: Dict):
        """保存节点记录到Redis"""
        try:
            key = f"node:{node_id}"
            self.redis_client.setex(key, 86400, json.dumps(node_record))  # 24小时过期
        except Exception as e:
            logger.error(f"保存节点记录失败: {str(e)}")
            raise
    
    async def _get_node_record(self, node_id: str) -> Optional[Dict]:
        """从Redis获取节点记录"""
        try:
            key = f"node:{node_id}"
            data = self.redis_client.get(key)
            return json.loads(data) if data else None
        except Exception as e:
            logger.error(f"获取节点记录失败: {str(e)}")
            return None
    
    async def _save_node_metrics(self, node_id: str, metrics: Dict):
        """保存节点指标到时序数据"""
        try:
            # 保存到Redis时序数据结构
            timestamp = int(datetime.now().timestamp())
            key = f"metrics:{node_id}"
            
            # 使用Redis的有序集合存储时序数据
            metric_data = json.dumps(metrics)
            self.redis_client.zadd(key, {metric_data: timestamp})
            
            # 只保留最近24小时的数据
            cutoff_time = timestamp - 86400
            self.redis_client.zremrangebyscore(key, 0, cutoff_time)
            
        except Exception as e:
            logger.error(f"保存节点指标失败: {str(e)}")
    
    async def _get_node_historical_metrics(self, node_id: str, hours: int = 24) -> List[Dict]:
        """获取节点历史指标"""
        try:
            key = f"metrics:{node_id}"
            cutoff_time = int(datetime.now().timestamp()) - (hours * 3600)
            
            # 从Redis获取时序数据
            raw_data = self.redis_client.zrangebyscore(key, cutoff_time, "+inf", withscores=True)
            
            metrics = []
            for data, timestamp in raw_data:
                metric = json.loads(data)
                metric["timestamp"] = datetime.fromtimestamp(timestamp).isoformat()
                metrics.append(metric)
            
            return metrics
            
        except Exception as e:
            logger.error(f"获取节点历史指标失败: {str(e)}")
            return []
    
    async def _get_node_running_tasks(self, node_id: str) -> List[Dict]:
        """获取节点运行的任务"""
        try:
            # 从Redis获取分配给该节点的任务
            task_keys = self.redis_client.keys("task:*")
            running_tasks = []
            
            for key in task_keys:
                task_data = self.redis_client.get(key)
                if task_data:
                    task_info = json.loads(task_data)
                    if (task_info.get("assigned_node") == node_id and 
                        task_info.get("status") in ["pending", "running"]):
                        running_tasks.append(task_info)
            
            return running_tasks
            
        except Exception as e:
            logger.error(f"获取节点运行任务失败: {str(e)}")
            return []
    
    async def _check_node_online_status(self, node_record: Dict):
        """检查节点在线状态"""
        try:
            last_heartbeat = datetime.fromisoformat(node_record["last_heartbeat"])
            if datetime.now() - last_heartbeat > timedelta(seconds=self.heartbeat_timeout):
                node_record["status"] = "NotReady"
            elif node_record["status"] == "NotReady":
                # 如果心跳恢复，状态改为Ready
                node_record["status"] = "Ready"
        except Exception as e:
            logger.error(f"检查节点在线状态失败: {str(e)}")
    
    async def _create_k8s_node(self, node_record: Dict):
        """创建K8s Node对象"""
        try:
            node_body = client.V1Node(
                metadata=client.V1ObjectMeta(
                    name=node_record["node_id"],
                    labels=node_record["labels"]
                ),
                spec=client.V1NodeSpec(
                    external_id=node_record["node_id"]
                ),
                status=client.V1NodeStatus(
                    addresses=[
                        client.V1NodeAddress(
                            type="InternalIP",
                            address=node_record["ip_address"]
                        )
                    ],
                    conditions=[
                        client.V1NodeCondition(
                            type="Ready",
                            status="True",
                            last_heartbeat_time=datetime.now(),
                            last_transition_time=datetime.now(),
                            reason="NodeReady",
                            message="Node is ready"
                        )
                    ]
                )
            )
            
            self.core_v1.create_node(body=node_body)
            logger.info(f"K8s Node创建成功: {node_record['node_id']}")
            
        except Exception as e:
            logger.error(f"创建K8s Node失败: {str(e)}")
    
    async def _update_k8s_node_status(self, node_id: str, status: str):
        """更新K8s Node状态"""
        try:
            # 获取现有Node
            node = self.core_v1.read_node(name=node_id)
            
            # 更新状态
            for condition in node.status.conditions:
                if condition.type == "Ready":
                    condition.status = "True" if status == "Ready" else "False"
                    condition.last_heartbeat_time = datetime.now()
                    condition.last_transition_time = datetime.now()
                    break
            
            # 更新Node
            self.core_v1.patch_node_status(name=node_id, body=node)
            
        except Exception as e:
            logger.error(f"更新K8s Node状态失败: {str(e)}")
    
    async def _evict_node_pods(self, node_id: str):
        """驱逐节点上的Pod"""
        try:
            # 获取节点上的所有Pod
            pods = self.core_v1.list_pod_for_all_namespaces(
                field_selector=f"spec.nodeName={node_id}"
            )
            
            # 驱逐每个Pod
            for pod in pods.items:
                try:
                    self.core_v1.delete_namespaced_pod(
                        name=pod.metadata.name,
                        namespace=pod.metadata.namespace
                    )
                    logger.info(f"Pod驱逐成功: {pod.metadata.name}")
                except Exception as e:
                    logger.error(f"驱逐Pod失败: {pod.metadata.name}, {str(e)}")
            
        except Exception as e:
            logger.error(f"驱逐节点Pod失败: {str(e)}")
    
    async def _delete_k8s_node(self, node_id: str):
        """删除K8s Node对象"""
        try:
            self.core_v1.delete_node(name=node_id)
            logger.info(f"K8s Node删除成功: {node_id}")
        except Exception as e:
            logger.error(f"删除K8s Node失败: {str(e)}")
    
    async def _cleanup_node_data(self, node_id: str):
        """清理节点相关数据"""
        try:
            # 删除指标数据
            self.redis_client.delete(f"metrics:{node_id}")
            
            # 删除负载数据
            self.redis_client.delete(f"node_load:{node_id}")
            
            # 删除延迟数据
            self.redis_client.delete(f"node_latency:{node_id}")
            
            logger.info(f"节点数据清理完成: {node_id}")
            
        except Exception as e:
            logger.error(f"清理节点数据失败: {str(e)}")

if __name__ == "__main__":
    # 测试节点控制器
    async def test_node_controller():
        controller = NodeController()
        
        # 使用实际的节点数据结构进行测试
        node_info = {
            "hostname": "test-worker-1",
            "ip_address": "192.168.1.100",
            "resources": {
                "cpu_cores": 8,
                "memory_gb": 16,
                "gpu_count": 1,
                "gpu_type": "nvidia",
                "gpu_memory": 8,
                "disk_gb": 500,
                "network_bandwidth": "1Gbps"
            },
            "region": "shanghai",
            "os": "linux",
            "version": "1.0.0",
            "capabilities": ["gpu", "image_generation", "text_generation"],
            "labels": {
                "hardware": "gpu-nvidia",
                "model": "stable-diffusion"
            }
        }
        
        result = await controller.register_node(node_info)
        print(f"注册结果: {result}")
        
        if result["status"] == "success":
            node_id = result["node_id"]
            
            # 使用实际的指标数据结构进行测试
            metrics = {
                "cpu_usage": 0.3,
                "memory_usage": 0.4,
                "gpu_usage": 0.25,
                "gpu_memory_usage": 0.2,
                "disk_usage": 0.5,
                "network_io": {
                    "bytes_sent": 1024000,
                    "bytes_received": 2048000
                },
                "gpu_temperature": 65.0,
                "load_average": [1.2, 1.5, 1.8],
                "timestamp": datetime.now().isoformat()
            }
            
            success = await controller.update_node_heartbeat(node_id, metrics)
            print(f"心跳更新: {success}")
            
            # 获取节点信息
            node_info = await controller.get_node_info(node_id)
            print(f"节点信息: {node_info}")
    
    asyncio.run(test_node_controller())