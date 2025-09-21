"""
Worker节点代理模块

负责Worker节点的核心功能：
- 节点注册和认证
- 任务接收和执行
- 资源监控和上报
- 与控制层通信
"""

import asyncio
import logging
import json
import platform
import psutil
import subprocess
import os
import time
from typing import Dict, List, Optional
from datetime import datetime, timedelta
import hashlib
import socket
import threading

import requests
import redis
import pika
from kubernetes import client, config
import GPUtil

logger = logging.getLogger(__name__)

class WorkerAgent:
    """Worker节点代理类"""
    
    def __init__(self, config_path: str = "worker_config.yaml"):
        self.config = self._load_config(config_path)
        self.node_id = None
        self.node_info = {}
        self.is_registered = False
        self.is_running = False
        
        # 初始化组件
        self.redis_client = None
        self.rabbitmq_connection = None
        self.rabbitmq_channel = None
        
        # 心跳和监控配置
        self.heartbeat_interval = 30  # 30秒心跳间隔
        self.metrics_interval = 15    # 15秒指标收集间隔
        
        # 任务执行状态
        self.running_tasks = {}
        self.task_lock = threading.Lock()
        
        logger.info("Worker节点代理初始化完成")
    
    def _load_config(self, config_path: str) -> Dict:
        """加载配置文件"""
        try:
            import yaml
            with open(config_path, 'r', encoding='utf-8') as f:
                return yaml.safe_load(f)
        except Exception as e:
            logger.warning(f"加载配置文件失败，使用默认配置: {str(e)}")
            return {
                "control_plane": {
                    "api_endpoint": "https://api.distributed-ai.com",
                    "heartbeat_endpoint": "/api/nodes/heartbeat"
                },
                "node": {
                    "max_concurrent_tasks": 4,
                    "resource_limits": {
                        "cpu_limit": 0.8,
                        "memory_limit": 0.7,
                        "gpu_memory_limit": 0.5
                    }
                },
                "storage": {
                    "model_cache_dir": "/opt/models",
                    "output_dir": "/opt/output",
                    "max_cache_size": "50GB"
                }
            }
    
    async def start(self):
        """启动Worker节点代理"""
        try:
            logger.info("启动Worker节点代理...")
            
            # 收集节点信息
            self.node_info = await self._collect_node_info()
            
            # 注册到控制层
            registration_result = await self._register_to_control_plane()
            if not registration_result:
                logger.error("节点注册失败，退出")
                return
            
            # 初始化连接
            await self._init_connections()
            
            # 启动后台任务
            self.is_running = True
            tasks = [
                asyncio.create_task(self._heartbeat_loop()),
                asyncio.create_task(self._metrics_collection_loop()),
                asyncio.create_task(self._task_listener_loop()),
                asyncio.create_task(self._health_check_loop())
            ]
            
            logger.info(f"Worker节点代理启动成功，节点ID: {self.node_id}")
            
            # 等待所有任务完成
            await asyncio.gather(*tasks)
            
        except Exception as e:
            logger.error(f"启动Worker节点代理失败: {str(e)}")
            await self.stop()
    
    async def stop(self):
        """停止Worker节点代理"""
        try:
            logger.info("停止Worker节点代理...")
            
            self.is_running = False
            
            # 停止所有运行中的任务
            await self._stop_all_tasks()
            
            # 注销节点
            await self._unregister_from_control_plane()
            
            # 关闭连接
            if self.rabbitmq_connection:
                self.rabbitmq_connection.close()
            
            logger.info("Worker节点代理已停止")
            
        except Exception as e:
            logger.error(f"停止Worker节点代理失败: {str(e)}")
    
    async def _collect_node_info(self) -> Dict:
        """收集节点信息"""
        try:
            # 基本系统信息
            node_info = {
                "hostname": socket.gethostname(),
                "ip_address": self._get_local_ip(),
                "os": platform.system(),
                "os_version": platform.version(),
                "architecture": platform.machine(),
                "python_version": platform.python_version()
            }
            
            # CPU信息
            cpu_info = {
                "cpu_cores": psutil.cpu_count(logical=False),
                "cpu_threads": psutil.cpu_count(logical=True),
                "cpu_freq": psutil.cpu_freq().max if psutil.cpu_freq() else 0,
                "cpu_model": platform.processor()
            }
            
            # 内存信息
            memory = psutil.virtual_memory()
            memory_info = {
                "memory_total": memory.total,
                "memory_gb": round(memory.total / (1024**3), 2)
            }
            
            # 磁盘信息
            disk = psutil.disk_usage('/')
            disk_info = {
                "disk_total": disk.total,
                "disk_gb": round(disk.total / (1024**3), 2),
                "disk_free": disk.free,
                "disk_free_gb": round(disk.free / (1024**3), 2)
            }
            
            # GPU信息
            gpu_info = await self._collect_gpu_info()
            
            # 网络信息
            network_info = await self._collect_network_info()
            
            # 合并所有信息
            node_info.update({
                "resources": {
                    **cpu_info,
                    **memory_info,
                    **disk_info,
                    **gpu_info,
                    **network_info
                },
                "capabilities": self._get_node_capabilities(),
                "region": self._detect_region(),
                "collected_at": datetime.now().isoformat()
            })
            
            return node_info
            
        except Exception as e:
            logger.error(f"收集节点信息失败: {str(e)}")
            return {}
    
    async def _collect_gpu_info(self) -> Dict:
        """收集GPU信息"""
        try:
            gpu_info = {
                "gpu_count": 0,
                "gpu_type": "none",
                "gpu_memory": 0,
                "gpu_driver": "none"
            }
            
            # 尝试获取NVIDIA GPU信息
            try:
                gpus = GPUtil.getGPUs()
                if gpus:
                    gpu_info["gpu_count"] = len(gpus)
                    gpu_info["gpu_type"] = "nvidia"
                    gpu_info["gpu_memory"] = max([gpu.memoryTotal for gpu in gpus])
                    gpu_info["gpu_driver"] = gpus[0].driver
                    gpu_info["gpu_models"] = [gpu.name for gpu in gpus]
            except Exception:
                pass
            
            # 尝试检测AMD GPU
            if gpu_info["gpu_count"] == 0:
                try:
                    result = subprocess.run(['rocm-smi', '--showproductname'], 
                                          capture_output=True, text=True, timeout=5)
                    if result.returncode == 0 and result.stdout:
                        gpu_info["gpu_type"] = "amd"
                        gpu_info["gpu_count"] = len(result.stdout.strip().split('\n')) - 1
                except Exception:
                    pass
            
            return gpu_info
            
        except Exception as e:
            logger.error(f"收集GPU信息失败: {str(e)}")
            return {"gpu_count": 0, "gpu_type": "none", "gpu_memory": 0}
    
    def _has_gpu(self) -> bool:
        """检查是否有可用的GPU"""
        try:
            gpus = GPUtil.getGPUs()
            return len(gpus) > 0
        except Exception as e:
            logger.debug(f"GPU检测失败: {e}")
            return False
    
    async def _collect_network_info(self) -> Dict:
        """收集网络信息"""
        try:
            network_info = {}
            
            # 网络接口信息
            net_io = psutil.net_io_counters()
            if net_io:
                network_info.update({
                    "network_bytes_sent": net_io.bytes_sent,
                    "network_bytes_recv": net_io.bytes_recv,
                    "network_packets_sent": net_io.packets_sent,
                    "network_packets_recv": net_io.packets_recv
                })
            
            # 测试网络延迟
            latency = await self._test_network_latency()
            network_info["network_latency"] = latency
            
            # 测试带宽
            bandwidth = await self._test_network_bandwidth()
            network_info.update(bandwidth)
            
            return network_info
            
        except Exception as e:
            logger.error(f"收集网络信息失败: {str(e)}")
            return {}
    
    async def _test_network_latency(self) -> float:
        """测试网络延迟"""
        try:
            import ping3
            control_plane_host = self.config["control_plane"]["api_endpoint"].split("//")[1].split("/")[0]
            latency = ping3.ping(control_plane_host, timeout=5)
            return latency * 1000 if latency else 999.0  # 转换为毫秒
        except Exception:
            return 50.0  # 默认延迟
    
    async def _test_network_bandwidth(self) -> Dict:
        """测试网络带宽"""
        try:
            # 简单的带宽测试，实际应该使用更专业的工具
            return {
                "upload_mbps": 10.0,    # 默认值
                "download_mbps": 100.0  # 默认值
            }
        except Exception:
            return {"upload_mbps": 0, "download_mbps": 0}
    
    def _get_local_ip(self) -> str:
        """获取本地IP地址"""
        try:
            # 连接到外部地址获取本地IP
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            s.close()
            return ip
        except Exception:
            return "127.0.0.1"
    
    def _get_node_capabilities(self) -> List[str]:
        """获取节点能力"""
        capabilities = ["cpu-compute"]
        
        # 检查GPU能力
        if self.node_info.get("resources", {}).get("gpu_count", 0) > 0:
            capabilities.append("gpu-compute")
            gpu_type = self.node_info.get("resources", {}).get("gpu_type")
            if gpu_type:
                capabilities.append(f"gpu-{gpu_type}")
        
        # 检查容器运行时
        if self._check_docker_available():
            capabilities.append("docker")
        
        if self._check_containerd_available():
            capabilities.append("containerd")
        
        # 检查AI框架
        if self._check_pytorch_available():
            capabilities.append("pytorch")
        
        if self._check_tensorflow_available():
            capabilities.append("tensorflow")
        
        return capabilities
    
    def _check_docker_available(self) -> bool:
        """检查Docker是否可用"""
        try:
            result = subprocess.run(['docker', '--version'], 
                                  capture_output=True, timeout=5)
            return result.returncode == 0
        except Exception:
            return False
    
    def _check_containerd_available(self) -> bool:
        """检查containerd是否可用"""
        try:
            return os.path.exists('/run/containerd/containerd.sock')
        except Exception:
            return False
    
    def _check_pytorch_available(self) -> bool:
        """检查PyTorch是否可用"""
        try:
            import torch
            return True
        except ImportError:
            return False
    
    def _check_tensorflow_available(self) -> bool:
        """检查TensorFlow是否可用"""
        try:
            import tensorflow
            return True
        except ImportError:
            return False
    
    def _detect_region(self) -> str:
        """检测节点所在区域"""
        try:
            # 简单的区域检测，实际应该使用更准确的方法
            import requests
            response = requests.get('http://ip-api.com/json/', timeout=5)
            if response.status_code == 200:
                data = response.json()
                return data.get('city', 'unknown')
        except Exception:
            pass
        return 'unknown'
    
    async def _register_to_control_plane(self) -> bool:
        """注册到控制层"""
        try:
            registration_url = f"{self.config['control_plane']['api_endpoint']}/api/nodes/register"
            
            response = requests.post(
                registration_url,
                json=self.node_info,
                timeout=30
            )
            
            if response.status_code == 200:
                result = response.json()
                if result.get("status") == "success":
                    self.node_id = result.get("node_id")
                    self.is_registered = True
                    
                    # 保存证书和密钥
                    await self._save_certificates(result)
                    
                    logger.info(f"节点注册成功: {self.node_id}")
                    return True
                else:
                    logger.error(f"节点注册失败: {result.get('message')}")
                    return False
            else:
                logger.error(f"节点注册请求失败: {response.status_code}")
                return False
                
        except Exception as e:
            logger.error(f"注册到控制层失败: {str(e)}")
            return False
    
    async def _save_certificates(self, registration_result: Dict):
        """保存证书和密钥"""
        try:
            cert_dir = "/etc/distributed-ai/certs"
            os.makedirs(cert_dir, exist_ok=True)
            
            # 保存节点证书
            with open(f"{cert_dir}/node.crt", 'w') as f:
                f.write(registration_result.get("certificate", ""))
            
            # 保存私钥
            with open(f"{cert_dir}/node.key", 'w') as f:
                f.write(registration_result.get("private_key", ""))
            
            # 保存CA证书
            with open(f"{cert_dir}/ca.crt", 'w') as f:
                f.write(registration_result.get("ca_certificate", ""))
            
            # 设置文件权限
            os.chmod(f"{cert_dir}/node.key", 0o600)
            
            logger.info("证书保存成功")
            
        except Exception as e:
            logger.error(f"保存证书失败: {str(e)}")
    
    async def _init_connections(self):
        """初始化连接"""
        try:
            # 初始化Redis连接
            self.redis_client = redis.Redis(
                host=self.config.get("redis", {}).get("host", "localhost"),
                port=self.config.get("redis", {}).get("port", 6379),
                db=0
            )
            
            # 初始化RabbitMQ连接
            self.rabbitmq_connection = pika.BlockingConnection(
                pika.ConnectionParameters(
                    host=self.config.get("rabbitmq", {}).get("host", "localhost")
                )
            )
            self.rabbitmq_channel = self.rabbitmq_connection.channel()
            
            logger.info("连接初始化完成")
            
        except Exception as e:
            logger.error(f"初始化连接失败: {str(e)}")
            raise
    
    async def _heartbeat_loop(self):
        """心跳循环"""
        while self.is_running:
            try:
                await self._send_heartbeat()
                await asyncio.sleep(self.heartbeat_interval)
            except Exception as e:
                logger.error(f"心跳发送失败: {str(e)}")
                await asyncio.sleep(self.heartbeat_interval)
    
    async def _send_heartbeat(self):
        """发送心跳"""
        try:
            # 收集当前指标
            current_metrics = await self._collect_current_metrics()
            
            heartbeat_url = f"{self.config['control_plane']['api_endpoint']}{self.config['control_plane']['heartbeat_endpoint']}"
            
            heartbeat_data = {
                "node_id": self.node_id,
                "timestamp": datetime.now().isoformat(),
                "status": "ready",
                "metrics": current_metrics,
                "running_tasks": list(self.running_tasks.keys())
            }
            
            response = requests.post(
                heartbeat_url,
                json=heartbeat_data,
                timeout=10
            )
            
            if response.status_code == 200:
                logger.debug(f"心跳发送成功: {self.node_id}")
            else:
                logger.warning(f"心跳发送失败: {response.status_code}")
                
        except Exception as e:
            logger.error(f"发送心跳失败: {str(e)}")
    
    async def _collect_current_metrics(self) -> Dict:
        """收集当前指标"""
        try:
            # CPU指标
            cpu_percent = psutil.cpu_percent(interval=1)
            
            # 内存指标
            memory = psutil.virtual_memory()
            
            # 磁盘指标
            disk = psutil.disk_usage('/')
            
            # GPU指标
            gpu_metrics = {}
            try:
                gpus = GPUtil.getGPUs()
                if gpus:
                    gpu_metrics = {
                        "gpu_usage": max([gpu.load * 100 for gpu in gpus]),
                        "gpu_memory_usage": max([gpu.memoryUtil * 100 for gpu in gpus]),
                        "gpu_temperature": max([gpu.temperature for gpu in gpus])
                    }
            except Exception:
                pass
            
            # 网络指标
            net_io = psutil.net_io_counters()
            
            metrics = {
                "cpu_usage": cpu_percent / 100.0,
                "memory_usage": memory.percent / 100.0,
                "memory_available": memory.available,
                "disk_usage": (disk.total - disk.free) / disk.total,
                "disk_free": disk.free,
                "network_bytes_sent": net_io.bytes_sent if net_io else 0,
                "network_bytes_recv": net_io.bytes_recv if net_io else 0,
                "load_average": os.getloadavg()[0] if hasattr(os, 'getloadavg') else 0,
                "timestamp": datetime.now().isoformat()
            }
            
            metrics.update(gpu_metrics)
            return metrics
            
        except Exception as e:
            logger.error(f"收集当前指标失败: {str(e)}")
            return {}
    
    async def _metrics_collection_loop(self):
        """指标收集循环"""
        while self.is_running:
            try:
                metrics = await self._collect_current_metrics()
                
                # 保存指标到本地缓存
                if self.redis_client:
                    self.redis_client.setex(
                        f"node_metrics:{self.node_id}",
                        300,  # 5分钟过期
                        json.dumps(metrics)
                    )
                
                await asyncio.sleep(self.metrics_interval)
                
            except Exception as e:
                logger.error(f"指标收集失败: {str(e)}")
                await asyncio.sleep(self.metrics_interval)
    
    async def _task_listener_loop(self):
        """任务监听循环"""
        while self.is_running:
            try:
                # 监听任务队列
                method, properties, body = self.rabbitmq_channel.basic_get(
                    queue='task_queue',
                    auto_ack=False
                )
                
                if method:
                    task_data = json.loads(body)
                    
                    # 检查任务是否分配给当前节点
                    if task_data.get("target_node") == self.node_id:
                        await self._handle_task(task_data, method.delivery_tag)
                    else:
                        # 不是分配给当前节点的任务，重新放回队列
                        self.rabbitmq_channel.basic_nack(
                            delivery_tag=method.delivery_tag,
                            requeue=True
                        )
                
                await asyncio.sleep(1)
                
            except Exception as e:
                logger.error(f"任务监听失败: {str(e)}")
                await asyncio.sleep(5)
    
    async def _handle_task(self, task_data: Dict, delivery_tag: int):
        """处理任务"""
        try:
            task_id = task_data.get("task_id")
            
            # 检查并发任务限制
            if len(self.running_tasks) >= self.config["node"]["max_concurrent_tasks"]:
                logger.warning(f"达到最大并发任务数，拒绝任务: {task_id}")
                self.rabbitmq_channel.basic_nack(
                    delivery_tag=delivery_tag,
                    requeue=True
                )
                return
            
            # 确认消息
            self.rabbitmq_channel.basic_ack(delivery_tag=delivery_tag)
            
            # 添加到运行任务列表
            with self.task_lock:
                self.running_tasks[task_id] = {
                    "task_data": task_data,
                    "start_time": datetime.now(),
                    "status": "running"
                }
            
            logger.info(f"开始执行任务: {task_id}")
            
            # 异步执行任务
            asyncio.create_task(self._execute_task(task_id, task_data))
            
        except Exception as e:
            logger.error(f"处理任务失败: {str(e)}")
            # 拒绝消息并重新排队
            self.rabbitmq_channel.basic_nack(
                delivery_tag=delivery_tag,
                requeue=True
            )
    
    async def _execute_task(self, task_id: str, task_data: Dict):
        """执行任务"""
        try:
            task_type = task_data.get("task_type")
            
            if task_type == "image_generation":
                result = await self._execute_image_generation_task(task_id, task_data)
            elif task_type == "text_generation":
                result = await self._execute_text_generation_task(task_id, task_data)
            else:
                raise ValueError(f"不支持的任务类型: {task_type}")
            
            # 保存任务结果
            await self._save_task_result(task_id, result)
            
            # 更新任务状态
            with self.task_lock:
                if task_id in self.running_tasks:
                    self.running_tasks[task_id]["status"] = "completed"
                    self.running_tasks[task_id]["end_time"] = datetime.now()
            
            logger.info(f"任务执行完成: {task_id}")
            
        except Exception as e:
            logger.error(f"任务执行失败: {task_id}, {str(e)}")
            
            # 更新任务状态为失败
            with self.task_lock:
                if task_id in self.running_tasks:
                    self.running_tasks[task_id]["status"] = "failed"
                    self.running_tasks[task_id]["error"] = str(e)
                    self.running_tasks[task_id]["end_time"] = datetime.now()
        
        finally:
            # 清理任务
            await asyncio.sleep(60)  # 保留1分钟用于状态查询
            with self.task_lock:
                self.running_tasks.pop(task_id, None)
    
    async def _execute_image_generation_task(self, task_id: str, task_data: Dict) -> Dict:
        """执行图像生成任务"""
        logger.info(f"执行图像生成任务: {task_id}")
        
        try:
            # 获取任务参数
            prompt = task_data.get("prompt", "")
            model_name = task_data.get("model_name", "stable-diffusion")
            parameters = task_data.get("parameters", {})
            width = parameters.get("width", 512)
            height = parameters.get("height", 512)
            steps = parameters.get("steps", 20)
            guidance_scale = parameters.get("guidance_scale", 7.5)
            
            # 检查模型是否可用
            model_path = await self.model_manager.get_model(model_name)
            if not model_path:
                raise RuntimeError(f"模型 {model_name} 不可用")
            
            # 创建容器执行任务
            container_config = {
                "image": f"distributed-ai/model-{model_name}:latest",
                "environment": {
                    "PROMPT": prompt,
                    "WIDTH": str(width),
                    "HEIGHT": str(height),
                    "STEPS": str(steps),
                    "GUIDANCE_SCALE": str(guidance_scale),
                    "OUTPUT_PATH": f"/output/{task_id}.png"
                },
                "volumes": {
                    model_path: {"bind": "/models", "mode": "ro"},
                    f"/tmp/ai_output/{task_id}": {"bind": "/output", "mode": "rw"}
                },
                "working_dir": "/app",
                "command": ["python", "generate_image.py"]
            }
            
            # 如果有GPU，添加GPU支持
            if self._has_gpu():
                container_config["device_requests"] = [
                    docker.types.DeviceRequest(count=-1, capabilities=[['gpu']])
                ]
            
            # 运行容器
            result = await self.container_runtime.run_container(
                f"ai-task-{task_id}",
                container_config,
                timeout=300  # 5分钟超时
            )
            
            # 读取生成的图像
            output_path = f"/tmp/ai_output/{task_id}/{task_id}.png"
            if os.path.exists(output_path):
                import base64
                with open(output_path, "rb") as f:
                    image_data = base64.b64encode(f.read()).decode()
                
                # 清理临时文件
                os.remove(output_path)
                
                return {
                    "result_type": "image",
                    "image_data": image_data,
                    "metadata": {
                        "width": width,
                        "height": height,
                        "model": model_name,
                        "prompt": prompt,
                        "steps": steps,
                        "guidance_scale": guidance_scale,
                        "execution_time": result.get("execution_time", 0)
                    }
                }
            else:
                raise RuntimeError("图像生成失败，未找到输出文件")
                
        except Exception as e:
            logger.error(f"图像生成任务执行失败: {e}")
            raise
    
    async def _execute_text_generation_task(self, task_id: str, task_data: Dict) -> Dict:
        """执行文本生成任务"""
        logger.info(f"执行文本生成任务: {task_id}")
        
        try:
            # 获取任务参数
            prompt = task_data.get("prompt", "")
            model_name = task_data.get("model_name", "llama-3-8b")
            parameters = task_data.get("parameters", {})
            max_tokens = parameters.get("max_tokens", 100)
            temperature = parameters.get("temperature", 0.7)
            top_p = parameters.get("top_p", 0.9)
            
            # 检查模型是否可用
            model_path = await self.model_manager.get_model(model_name)
            if not model_path:
                raise RuntimeError(f"模型 {model_name} 不可用")
            
            # 创建容器执行任务
            container_config = {
                "image": f"distributed-ai/model-{model_name}:latest",
                "environment": {
                    "PROMPT": prompt,
                    "MAX_TOKENS": str(max_tokens),
                    "TEMPERATURE": str(temperature),
                    "TOP_P": str(top_p),
                    "OUTPUT_PATH": f"/output/{task_id}.txt"
                },
                "volumes": {
                    model_path: {"bind": "/models", "mode": "ro"},
                    f"/tmp/ai_output/{task_id}": {"bind": "/output", "mode": "rw"}
                },
                "working_dir": "/app",
                "command": ["python", "generate_text.py"]
            }
            
            # 如果有GPU，添加GPU支持
            if self._has_gpu():
                container_config["device_requests"] = [
                    docker.types.DeviceRequest(count=-1, capabilities=[['gpu']])
                ]
            
            # 运行容器
            result = await self.container_runtime.run_container(
                f"ai-task-{task_id}",
                container_config,
                timeout=120  # 2分钟超时
            )
            
            # 读取生成的文本
            output_path = f"/tmp/ai_output/{task_id}/{task_id}.txt"
            if os.path.exists(output_path):
                with open(output_path, "r", encoding="utf-8") as f:
                    generated_text = f.read().strip()
                
                # 清理临时文件
                os.remove(output_path)
                
                return {
                    "result_type": "text",
                    "text": generated_text,
                    "metadata": {
                        "model": model_name,
                        "prompt": prompt,
                        "max_tokens": max_tokens,
                        "temperature": temperature,
                        "top_p": top_p,
                        "tokens_generated": len(generated_text.split()),
                        "execution_time": result.get("execution_time", 0)
                    }
                }
            else:
                raise RuntimeError("文本生成失败，未找到输出文件")
                
        except Exception as e:
            logger.error(f"文本生成任务执行失败: {e}")
            raise
        
        return {
            "result_type": "text",
            "text_data": f"Generated response for: {task_data.get('prompt')}",
            "metadata": {
                "model": task_data.get("model_name"),
                "prompt": task_data.get("prompt"),
                "tokens": 100
            }
        }
    
    async def _save_task_result(self, task_id: str, result: Dict):
        """保存任务结果"""
        try:
            if self.redis_client:
                self.redis_client.setex(
                    f"result:{task_id}",
                    86400,  # 24小时过期
                    json.dumps(result)
                )
            
            logger.info(f"任务结果保存成功: {task_id}")
            
        except Exception as e:
            logger.error(f"保存任务结果失败: {str(e)}")
    
    async def _health_check_loop(self):
        """健康检查循环"""
        while self.is_running:
            try:
                await self._perform_health_check()
                await asyncio.sleep(60)  # 每分钟检查一次
            except Exception as e:
                logger.error(f"健康检查失败: {str(e)}")
                await asyncio.sleep(60)
    
    async def _perform_health_check(self):
        """执行健康检查"""
        try:
            # 检查系统资源
            cpu_usage = psutil.cpu_percent(interval=1)
            memory = psutil.virtual_memory()
            
            # 检查是否资源过载
            if cpu_usage > 90:
                logger.warning(f"CPU使用率过高: {cpu_usage}%")
            
            if memory.percent > 90:
                logger.warning(f"内存使用率过高: {memory.percent}%")
            
            # 检查磁盘空间
            disk = psutil.disk_usage('/')
            if disk.free < 1024**3:  # 少于1GB
                logger.warning("磁盘空间不足")
            
            # 检查网络连接
            if not await self._check_network_connectivity():
                logger.warning("网络连接异常")
            
        except Exception as e:
            logger.error(f"健康检查执行失败: {str(e)}")
    
    async def _check_network_connectivity(self) -> bool:
        """检查网络连接"""
        try:
            response = requests.get(
                f"{self.config['control_plane']['api_endpoint']}/health",
                timeout=5
            )
            return response.status_code == 200
        except Exception:
            return False
    
    async def _stop_all_tasks(self):
        """停止所有运行中的任务"""
        try:
            with self.task_lock:
                running_task_ids = list(self.running_tasks.keys())
            
            for task_id in running_task_ids:
                logger.info(f"停止任务: {task_id}")
                try:
                    # 取消任务
                    task_info = self.running_tasks.get(task_id)
                    if task_info and 'task' in task_info:
                        task_info['task'].cancel()
                    
                    # 停止相关容器
                    container_name = f"ai-task-{task_id}"
                    await self.container_runtime.stop_container(container_name)
                    
                    # 清理任务状态
                    if task_id in self.running_tasks:
                        del self.running_tasks[task_id]
                    
                    # 清理临时文件
                    temp_dir = f"/tmp/ai_output/{task_id}"
                    if os.path.exists(temp_dir):
                        import shutil
                        shutil.rmtree(temp_dir, ignore_errors=True)
                    
                    logger.info(f"任务 {task_id} 已停止")
                    
                except Exception as e:
                    logger.error(f"停止任务 {task_id} 失败: {e}")
            
            logger.info("所有任务已停止")
            
        except Exception as e:
            logger.error(f"停止任务失败: {str(e)}")
    
    async def _unregister_from_control_plane(self):
        """从控制层注销"""
        try:
            if not self.is_registered or not self.node_id:
                return
            
            unregister_url = f"{self.config['control_plane']['api_endpoint']}/api/nodes/{self.node_id}"
            
            response = requests.delete(unregister_url, timeout=10)
            
            if response.status_code == 200:
                logger.info(f"节点注销成功: {self.node_id}")
            else:
                logger.warning(f"节点注销失败: {response.status_code}")
                
        except Exception as e:
            logger.error(f"节点注销失败: {str(e)}")

if __name__ == "__main__":
    # 测试Worker节点代理
    async def test_worker_agent():
        agent = WorkerAgent()
        
        try:
            await agent.start()
        except KeyboardInterrupt:
            logger.info("收到中断信号，停止Worker节点代理")
            await agent.stop()
    
    # 配置日志
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
    )
    
    asyncio.run(test_worker_agent())