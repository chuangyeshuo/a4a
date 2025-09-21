"""
Prometheus监控管理器

负责系统监控指标的收集、存储和查询：
- 指标收集和暴露
- 自定义指标定义
- 监控规则管理
- 数据查询接口
"""

import asyncio
import logging
import time
import json
from typing import Dict, List, Optional, Any
from datetime import datetime, timedelta
from dataclasses import dataclass
from prometheus_client import Counter, Gauge, Histogram, Summary, CollectorRegistry, generate_latest
from prometheus_client.core import REGISTRY
import aiohttp
import psutil
import GPUtil

logger = logging.getLogger(__name__)

@dataclass
class MetricDefinition:
    """指标定义"""
    name: str
    metric_type: str  # counter, gauge, histogram, summary
    description: str
    labels: List[str] = None
    buckets: List[float] = None  # 用于histogram

class PrometheusManager:
    """Prometheus监控管理器类"""
    
    def __init__(self, node_id: str, prometheus_url: str = "http://localhost:9090"):
        self.node_id = node_id
        self.prometheus_url = prometheus_url
        
        # 创建自定义注册表
        self.registry = CollectorRegistry()
        
        # 系统指标
        self.system_metrics = {}
        self.custom_metrics = {}
        
        # 监控配置
        self.scrape_interval = 15  # 15秒采集间隔
        self.retention_days = 30   # 30天数据保留
        
        # 初始化系统指标
        self._init_system_metrics()
        
        # 运行状态
        self.running = False
        
        logger.info(f"Prometheus监控管理器初始化完成，节点ID: {node_id}")
    
    def _init_system_metrics(self):
        """初始化系统指标"""
        try:
            # 节点基础指标
            self.system_metrics.update({
                # CPU指标
                'cpu_usage_percent': Gauge(
                    'node_cpu_usage_percent',
                    'CPU使用率百分比',
                    ['node_id', 'cpu'],
                    registry=self.registry
                ),
                'cpu_load_average': Gauge(
                    'node_cpu_load_average',
                    'CPU负载平均值',
                    ['node_id', 'period'],
                    registry=self.registry
                ),
                
                # 内存指标
                'memory_usage_bytes': Gauge(
                    'node_memory_usage_bytes',
                    '内存使用量（字节）',
                    ['node_id', 'type'],
                    registry=self.registry
                ),
                'memory_usage_percent': Gauge(
                    'node_memory_usage_percent',
                    '内存使用率百分比',
                    ['node_id'],
                    registry=self.registry
                ),
                
                # 磁盘指标
                'disk_usage_bytes': Gauge(
                    'node_disk_usage_bytes',
                    '磁盘使用量（字节）',
                    ['node_id', 'device', 'type'],
                    registry=self.registry
                ),
                'disk_usage_percent': Gauge(
                    'node_disk_usage_percent',
                    '磁盘使用率百分比',
                    ['node_id', 'device'],
                    registry=self.registry
                ),
                
                # 网络指标
                'network_bytes_total': Counter(
                    'node_network_bytes_total',
                    '网络传输字节总数',
                    ['node_id', 'device', 'direction'],
                    registry=self.registry
                ),
                'network_packets_total': Counter(
                    'node_network_packets_total',
                    '网络传输包总数',
                    ['node_id', 'device', 'direction'],
                    registry=self.registry
                ),
                
                # GPU指标
                'gpu_usage_percent': Gauge(
                    'node_gpu_usage_percent',
                    'GPU使用率百分比',
                    ['node_id', 'gpu_id'],
                    registry=self.registry
                ),
                'gpu_memory_usage_bytes': Gauge(
                    'node_gpu_memory_usage_bytes',
                    'GPU内存使用量（字节）',
                    ['node_id', 'gpu_id', 'type'],
                    registry=self.registry
                ),
                'gpu_temperature_celsius': Gauge(
                    'node_gpu_temperature_celsius',
                    'GPU温度（摄氏度）',
                    ['node_id', 'gpu_id'],
                    registry=self.registry
                ),
            })
            
            # 应用指标
            self.system_metrics.update({
                # 任务指标
                'tasks_total': Counter(
                    'ai_tasks_total',
                    'AI任务总数',
                    ['node_id', 'task_type', 'status'],
                    registry=self.registry
                ),
                'task_duration_seconds': Histogram(
                    'ai_task_duration_seconds',
                    'AI任务执行时间（秒）',
                    ['node_id', 'task_type'],
                    buckets=[1, 5, 10, 30, 60, 300, 600, 1800, 3600],
                    registry=self.registry
                ),
                'task_queue_size': Gauge(
                    'ai_task_queue_size',
                    '任务队列大小',
                    ['node_id', 'queue_type'],
                    registry=self.registry
                ),
                
                # 模型指标
                'model_load_duration_seconds': Histogram(
                    'ai_model_load_duration_seconds',
                    '模型加载时间（秒）',
                    ['node_id', 'model_name'],
                    buckets=[1, 5, 10, 30, 60, 120, 300],
                    registry=self.registry
                ),
                'model_inference_duration_seconds': Histogram(
                    'ai_model_inference_duration_seconds',
                    '模型推理时间（秒）',
                    ['node_id', 'model_name'],
                    buckets=[0.1, 0.5, 1, 2, 5, 10, 30, 60],
                    registry=self.registry
                ),
                'models_loaded': Gauge(
                    'ai_models_loaded',
                    '已加载模型数量',
                    ['node_id'],
                    registry=self.registry
                ),
                
                # P2P网络指标
                'p2p_peers_connected': Gauge(
                    'p2p_peers_connected',
                    'P2P连接的节点数',
                    ['node_id'],
                    registry=self.registry
                ),
                'p2p_bytes_transferred': Counter(
                    'p2p_bytes_transferred_total',
                    'P2P传输字节总数',
                    ['node_id', 'direction'],
                    registry=self.registry
                ),
                'p2p_chunks_transferred': Counter(
                    'p2p_chunks_transferred_total',
                    'P2P传输分片总数',
                    ['node_id', 'direction'],
                    registry=self.registry
                ),
                
                # 安全指标
                'security_channels_active': Gauge(
                    'security_channels_active',
                    '活跃安全通道数',
                    ['node_id'],
                    registry=self.registry
                ),
                'security_auth_attempts': Counter(
                    'security_auth_attempts_total',
                    '认证尝试总数',
                    ['node_id', 'result'],
                    registry=self.registry
                ),
            })
            
            logger.info(f"初始化了 {len(self.system_metrics)} 个系统指标")
            
        except Exception as e:
            logger.error(f"初始化系统指标失败: {str(e)}")
            raise
    
    async def start_monitoring(self):
        """启动监控"""
        try:
            self.running = True
            
            # 启动指标收集任务
            tasks = [
                asyncio.create_task(self._collect_system_metrics_loop()),
                asyncio.create_task(self._collect_application_metrics_loop())
            ]
            
            logger.info("监控系统启动成功")
            
            # 等待任务完成
            await asyncio.gather(*tasks)
            
        except Exception as e:
            logger.error(f"启动监控失败: {str(e)}")
            raise
    
    async def stop_monitoring(self):
        """停止监控"""
        try:
            self.running = False
            logger.info("监控系统已停止")
            
        except Exception as e:
            logger.error(f"停止监控失败: {str(e)}")
    
    async def _collect_system_metrics_loop(self):
        """系统指标收集循环"""
        while self.running:
            try:
                await self._collect_cpu_metrics()
                await self._collect_memory_metrics()
                await self._collect_disk_metrics()
                await self._collect_network_metrics()
                await self._collect_gpu_metrics()
                
                await asyncio.sleep(self.scrape_interval)
                
            except Exception as e:
                logger.error(f"系统指标收集失败: {str(e)}")
                await asyncio.sleep(self.scrape_interval)
    
    async def _collect_application_metrics_loop(self):
        """应用指标收集循环"""
        while self.running:
            try:
                await self._collect_task_metrics()
                await self._collect_model_metrics()
                await self._collect_p2p_metrics()
                await self._collect_security_metrics()
                
                await asyncio.sleep(self.scrape_interval)
                
            except Exception as e:
                logger.error(f"应用指标收集失败: {str(e)}")
                await asyncio.sleep(self.scrape_interval)
    
    async def _collect_cpu_metrics(self):
        """收集CPU指标"""
        try:
            # CPU使用率
            cpu_percent = psutil.cpu_percent(interval=1, percpu=True)
            for i, percent in enumerate(cpu_percent):
                self.system_metrics['cpu_usage_percent'].labels(
                    node_id=self.node_id,
                    cpu=f"cpu{i}"
                ).set(percent)
            
            # CPU负载平均值
            if hasattr(psutil, 'getloadavg'):
                load_avg = psutil.getloadavg()
                periods = ['1min', '5min', '15min']
                for i, period in enumerate(periods):
                    self.system_metrics['cpu_load_average'].labels(
                        node_id=self.node_id,
                        period=period
                    ).set(load_avg[i])
            
        except Exception as e:
            logger.error(f"收集CPU指标失败: {str(e)}")
    
    async def _collect_memory_metrics(self):
        """收集内存指标"""
        try:
            memory = psutil.virtual_memory()
            
            # 内存使用量
            memory_types = {
                'total': memory.total,
                'available': memory.available,
                'used': memory.used,
                'free': memory.free,
                'cached': getattr(memory, 'cached', 0),
                'buffers': getattr(memory, 'buffers', 0)
            }
            
            for mem_type, value in memory_types.items():
                self.system_metrics['memory_usage_bytes'].labels(
                    node_id=self.node_id,
                    type=mem_type
                ).set(value)
            
            # 内存使用率
            self.system_metrics['memory_usage_percent'].labels(
                node_id=self.node_id
            ).set(memory.percent)
            
        except Exception as e:
            logger.error(f"收集内存指标失败: {str(e)}")
    
    async def _collect_disk_metrics(self):
        """收集磁盘指标"""
        try:
            # 获取所有磁盘分区
            partitions = psutil.disk_partitions()
            
            for partition in partitions:
                try:
                    usage = psutil.disk_usage(partition.mountpoint)
                    device = partition.device
                    
                    # 磁盘使用量
                    disk_types = {
                        'total': usage.total,
                        'used': usage.used,
                        'free': usage.free
                    }
                    
                    for disk_type, value in disk_types.items():
                        self.system_metrics['disk_usage_bytes'].labels(
                            node_id=self.node_id,
                            device=device,
                            type=disk_type
                        ).set(value)
                    
                    # 磁盘使用率
                    usage_percent = (usage.used / usage.total) * 100
                    self.system_metrics['disk_usage_percent'].labels(
                        node_id=self.node_id,
                        device=device
                    ).set(usage_percent)
                    
                except Exception as e:
                    logger.debug(f"收集磁盘 {partition.device} 指标失败: {str(e)}")
            
        except Exception as e:
            logger.error(f"收集磁盘指标失败: {str(e)}")
    
    async def _collect_network_metrics(self):
        """收集网络指标"""
        try:
            # 网络IO统计
            net_io = psutil.net_io_counters(pernic=True)
            
            for interface, stats in net_io.items():
                # 网络字节数
                self.system_metrics['network_bytes_total'].labels(
                    node_id=self.node_id,
                    device=interface,
                    direction='sent'
                )._value._value = stats.bytes_sent
                
                self.system_metrics['network_bytes_total'].labels(
                    node_id=self.node_id,
                    device=interface,
                    direction='received'
                )._value._value = stats.bytes_recv
                
                # 网络包数
                self.system_metrics['network_packets_total'].labels(
                    node_id=self.node_id,
                    device=interface,
                    direction='sent'
                )._value._value = stats.packets_sent
                
                self.system_metrics['network_packets_total'].labels(
                    node_id=self.node_id,
                    device=interface,
                    direction='received'
                )._value._value = stats.packets_recv
            
        except Exception as e:
            logger.error(f"收集网络指标失败: {str(e)}")
    
    async def _collect_gpu_metrics(self):
        """收集GPU指标"""
        try:
            gpus = GPUtil.getGPUs()
            
            for gpu in gpus:
                gpu_id = str(gpu.id)
                
                # GPU使用率
                self.system_metrics['gpu_usage_percent'].labels(
                    node_id=self.node_id,
                    gpu_id=gpu_id
                ).set(gpu.load * 100)
                
                # GPU内存使用量
                self.system_metrics['gpu_memory_usage_bytes'].labels(
                    node_id=self.node_id,
                    gpu_id=gpu_id,
                    type='total'
                ).set(gpu.memoryTotal * 1024 * 1024)  # MB转字节
                
                self.system_metrics['gpu_memory_usage_bytes'].labels(
                    node_id=self.node_id,
                    gpu_id=gpu_id,
                    type='used'
                ).set(gpu.memoryUsed * 1024 * 1024)
                
                self.system_metrics['gpu_memory_usage_bytes'].labels(
                    node_id=self.node_id,
                    gpu_id=gpu_id,
                    type='free'
                ).set(gpu.memoryFree * 1024 * 1024)
                
                # GPU温度
                self.system_metrics['gpu_temperature_celsius'].labels(
                    node_id=self.node_id,
                    gpu_id=gpu_id
                ).set(gpu.temperature)
            
        except Exception as e:
            logger.debug(f"收集GPU指标失败: {str(e)}")
    
    async def _collect_task_metrics(self):
        """收集任务指标"""
        try:
            # 从Redis或数据库获取实际任务队列数据
            import redis
            try:
                redis_client = redis.Redis(host='localhost', port=6379, db=0, decode_responses=True)
                
                # 获取待处理任务数量
                pending_tasks = redis_client.llen('task_queue:pending') or 0
                running_tasks = redis_client.llen('task_queue:running') or 0
                
                self.system_metrics['task_queue_size'].labels(
                    node_id=self.node_id,
                    queue_type='pending'
                ).set(pending_tasks)
                
                self.system_metrics['task_queue_size'].labels(
                    node_id=self.node_id,
                    queue_type='running'
                ).set(running_tasks)
                
            except Exception as redis_error:
                logger.debug(f"Redis连接失败，使用默认值: {redis_error}")
                # Redis不可用时使用默认值
                self.system_metrics['task_queue_size'].labels(
                    node_id=self.node_id,
                    queue_type='pending'
                ).set(0)
                
                self.system_metrics['task_queue_size'].labels(
                    node_id=self.node_id,
                    queue_type='running'
                ).set(0)
            
        except Exception as e:
            logger.error(f"收集任务指标失败: {str(e)}")
    
    async def _collect_model_metrics(self):
        """收集模型指标"""
        try:
            # 从模型管理器获取实际数据
            import os
            import glob
            
            # 统计已加载的模型数量（通过检查模型缓存目录）
            model_cache_dir = "/opt/models"
            loaded_models = 0
            
            if os.path.exists(model_cache_dir):
                # 统计模型目录数量
                model_dirs = glob.glob(os.path.join(model_cache_dir, "*"))
                loaded_models = len([d for d in model_dirs if os.path.isdir(d)])
            
            self.system_metrics['models_loaded'].labels(
                node_id=self.node_id
            ).set(loaded_models)
            
        except Exception as e:
            logger.error(f"收集模型指标失败: {str(e)}")
    
    async def _collect_p2p_metrics(self):
        """收集P2P网络指标"""
        try:
            # 从P2P管理器获取实际数据
            try:
                # 尝试从P2P管理器API获取统计信息
                import aiohttp
                async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=2)) as session:
                    async with session.get('http://localhost:9000/stats') as response:
                        if response.status == 200:
                            stats = await response.json()
                            peer_count = stats.get('connected_peers', 0)
                        else:
                            peer_count = 0
            except Exception:
                # P2P服务不可用时使用默认值
                peer_count = 0
            
            self.system_metrics['p2p_peers_connected'].labels(
                node_id=self.node_id
            ).set(peer_count)
            
        except Exception as e:
            logger.error(f"收集P2P网络指标失败: {str(e)}")
    
    async def _collect_security_metrics(self):
        """收集安全指标"""
        try:
            # 从安全管理器获取实际数据
            try:
                # 尝试从安全管理器获取活跃通道数
                import aiohttp
                async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=2)) as session:
                    async with session.get('http://localhost:8443/security/stats') as response:
                        if response.status == 200:
                            stats = await response.json()
                            active_channels = stats.get('active_channels', 0)
                        else:
                            active_channels = 0
            except Exception:
                # 安全服务不可用时使用默认值
                active_channels = 0
            
            self.system_metrics['security_channels_active'].labels(
                node_id=self.node_id
            ).set(active_channels)
            
        except Exception as e:
            logger.error(f"收集安全指标失败: {str(e)}")
    
    def record_task_start(self, task_type: str):
        """记录任务开始"""
        self.system_metrics['tasks_total'].labels(
            node_id=self.node_id,
            task_type=task_type,
            status='started'
        ).inc()
    
    def record_task_completion(self, task_type: str, duration: float, success: bool):
        """记录任务完成"""
        status = 'completed' if success else 'failed'
        
        self.system_metrics['tasks_total'].labels(
            node_id=self.node_id,
            task_type=task_type,
            status=status
        ).inc()
        
        self.system_metrics['task_duration_seconds'].labels(
            node_id=self.node_id,
            task_type=task_type
        ).observe(duration)
    
    def record_model_load(self, model_name: str, duration: float):
        """记录模型加载"""
        self.system_metrics['model_load_duration_seconds'].labels(
            node_id=self.node_id,
            model_name=model_name
        ).observe(duration)
    
    def record_model_inference(self, model_name: str, duration: float):
        """记录模型推理"""
        self.system_metrics['model_inference_duration_seconds'].labels(
            node_id=self.node_id,
            model_name=model_name
        ).observe(duration)
    
    def record_p2p_transfer(self, direction: str, bytes_count: int, chunks_count: int = 1):
        """记录P2P传输"""
        self.system_metrics['p2p_bytes_transferred'].labels(
            node_id=self.node_id,
            direction=direction
        ).inc(bytes_count)
        
        self.system_metrics['p2p_chunks_transferred'].labels(
            node_id=self.node_id,
            direction=direction
        ).inc(chunks_count)
    
    def record_auth_attempt(self, success: bool):
        """记录认证尝试"""
        result = 'success' if success else 'failure'
        self.system_metrics['security_auth_attempts'].labels(
            node_id=self.node_id,
            result=result
        ).inc()
    
    def create_custom_metric(self, definition: MetricDefinition) -> Any:
        """创建自定义指标"""
        try:
            if definition.name in self.custom_metrics:
                logger.warning(f"指标已存在: {definition.name}")
                return self.custom_metrics[definition.name]
            
            labels = definition.labels or []
            
            if definition.metric_type == 'counter':
                metric = Counter(
                    definition.name,
                    definition.description,
                    labels,
                    registry=self.registry
                )
            elif definition.metric_type == 'gauge':
                metric = Gauge(
                    definition.name,
                    definition.description,
                    labels,
                    registry=self.registry
                )
            elif definition.metric_type == 'histogram':
                buckets = definition.buckets or [0.1, 0.5, 1, 2.5, 5, 10]
                metric = Histogram(
                    definition.name,
                    definition.description,
                    labels,
                    buckets=buckets,
                    registry=self.registry
                )
            elif definition.metric_type == 'summary':
                metric = Summary(
                    definition.name,
                    definition.description,
                    labels,
                    registry=self.registry
                )
            else:
                raise ValueError(f"不支持的指标类型: {definition.metric_type}")
            
            self.custom_metrics[definition.name] = metric
            
            logger.info(f"创建自定义指标: {definition.name}")
            
            return metric
            
        except Exception as e:
            logger.error(f"创建自定义指标失败: {str(e)}")
            raise
    
    def get_metrics_text(self) -> str:
        """获取指标文本格式"""
        try:
            return generate_latest(self.registry).decode('utf-8')
        except Exception as e:
            logger.error(f"生成指标文本失败: {str(e)}")
            return ""
    
    async def query_metrics(self, query: str, start_time: Optional[datetime] = None, 
                          end_time: Optional[datetime] = None) -> Dict:
        """查询指标"""
        try:
            params = {'query': query}
            
            if start_time and end_time:
                params.update({
                    'start': start_time.timestamp(),
                    'end': end_time.timestamp(),
                    'step': '15s'
                })
                endpoint = '/api/v1/query_range'
            else:
                endpoint = '/api/v1/query'
            
            async with aiohttp.ClientSession() as session:
                async with session.get(
                    f"{self.prometheus_url}{endpoint}",
                    params=params,
                    timeout=aiohttp.ClientTimeout(total=30)
                ) as response:
                    if response.status == 200:
                        return await response.json()
                    else:
                        logger.error(f"查询指标失败: {response.status}")
                        return {}
            
        except Exception as e:
            logger.error(f"查询指标失败: {str(e)}")
            return {}
    
    async def get_node_health_score(self) -> float:
        """获取节点健康评分"""
        try:
            # 查询关键指标
            queries = {
                'cpu_usage': f'avg(node_cpu_usage_percent{{node_id="{self.node_id}"}})',
                'memory_usage': f'node_memory_usage_percent{{node_id="{self.node_id}"}}',
                'disk_usage': f'avg(node_disk_usage_percent{{node_id="{self.node_id}"}})',
                'task_success_rate': f'rate(ai_tasks_total{{node_id="{self.node_id}",status="completed"}}[5m]) / rate(ai_tasks_total{{node_id="{self.node_id}"}}[5m])'
            }
            
            scores = {}
            for metric, query in queries.items():
                result = await self.query_metrics(query)
                if result.get('status') == 'success' and result.get('data', {}).get('result'):
                    value = float(result['data']['result'][0]['value'][1])
                    
                    # 计算评分（0-100）
                    if metric in ['cpu_usage', 'memory_usage', 'disk_usage']:
                        # 使用率越低评分越高
                        scores[metric] = max(0, 100 - value)
                    elif metric == 'task_success_rate':
                        # 成功率越高评分越高
                        scores[metric] = value * 100
                    else:
                        scores[metric] = 50  # 默认评分
                else:
                    scores[metric] = 50  # 默认评分
            
            # 计算综合评分
            weights = {
                'cpu_usage': 0.3,
                'memory_usage': 0.3,
                'disk_usage': 0.2,
                'task_success_rate': 0.2
            }
            
            health_score = sum(scores[metric] * weights[metric] for metric in scores)
            
            return min(100, max(0, health_score))
            
        except Exception as e:
            logger.error(f"获取节点健康评分失败: {str(e)}")
            return 50.0
    
    def get_monitoring_stats(self) -> Dict:
        """获取监控统计信息"""
        return {
            "node_id": self.node_id,
            "prometheus_url": self.prometheus_url,
            "system_metrics_count": len(self.system_metrics),
            "custom_metrics_count": len(self.custom_metrics),
            "scrape_interval": self.scrape_interval,
            "retention_days": self.retention_days,
            "running": self.running
        }

if __name__ == "__main__":
    # 测试Prometheus监控管理器
    async def test_prometheus_manager():
        manager = PrometheusManager("test-node-1")
        
        try:
            # 启动监控（后台任务）
            monitoring_task = asyncio.create_task(manager.start_monitoring())
            
            # 等待一段时间收集指标
            await asyncio.sleep(30)
            
            # 获取指标文本
            metrics_text = manager.get_metrics_text()
            print("指标样本:")
            print(metrics_text[:1000])
            
            # 获取健康评分
            health_score = await manager.get_node_health_score()
            print(f"节点健康评分: {health_score}")
            
            # 获取统计信息
            stats = manager.get_monitoring_stats()
            print(f"监控统计: {stats}")
            
            # 停止监控
            await manager.stop_monitoring()
            monitoring_task.cancel()
            
        except KeyboardInterrupt:
            logger.info("收到中断信号，停止监控")
            await manager.stop_monitoring()
    
    # 配置日志
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
    )
    
    asyncio.run(test_prometheus_manager())