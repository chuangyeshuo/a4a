"""
任务控制器模块

负责管理AI任务的生命周期：
- 任务创建和调度
- 任务状态监控
- 任务结果收集
- 任务故障处理
"""

import asyncio
import logging
from typing import Dict, List, Optional
from datetime import datetime, timedelta
import json
import uuid
import base64

from kubernetes import client, config
import redis
import pika
from PIL import Image
import io

logger = logging.getLogger(__name__)

class TaskController:
    """任务控制器类"""
    
    def __init__(self):
        # 初始化K8s客户端
        try:
            config.load_incluster_config()
        except:
            config.load_kube_config()
        
        self.k8s_client = client.ApiClient()
        self.core_v1 = client.CoreV1Api()
        self.apps_v1 = client.AppsV1Api()
        
        # 初始化Redis连接
        self.redis_client = redis.Redis(host='localhost', port=6379, db=0)
        
        # 初始化RabbitMQ连接
        self.rabbitmq_connection = None
        self.rabbitmq_channel = None
        self._init_rabbitmq()
        
        # 任务配置
        self.task_timeout = 1800  # 30分钟超时
        self.max_retries = 3
        
        # 启动后台任务
        asyncio.create_task(self._start_task_monitor())
        
        logger.info("任务控制器初始化完成")
    
    def _init_rabbitmq(self):
        """初始化RabbitMQ连接"""
        try:
            self.rabbitmq_connection = pika.BlockingConnection(
                pika.ConnectionParameters('localhost')
            )
            self.rabbitmq_channel = self.rabbitmq_connection.channel()
            
            # 声明队列
            self.rabbitmq_channel.queue_declare(queue='task_queue', durable=True)
            self.rabbitmq_channel.queue_declare(queue='result_queue', durable=True)
            
            logger.info("RabbitMQ连接初始化完成")
            
        except Exception as e:
            logger.error(f"RabbitMQ连接失败: {str(e)}")
    
    async def submit_task(self, task_id: str, task_data: Dict, target_node: str) -> bool:
        """
        提交任务到指定节点
        
        Args:
            task_id: 任务ID
            task_data: 任务数据
            target_node: 目标节点ID
            
        Returns:
            提交是否成功
        """
        try:
            # 创建K8s Pod来执行任务
            pod_created = await self._create_task_pod(task_id, task_data, target_node)
            if not pod_created:
                return False
            
            # 发送任务消息到队列
            await self._send_task_message(task_id, task_data, target_node)
            
            # 更新任务状态
            task_data["status"] = "submitted"
            task_data["submitted_at"] = datetime.now().isoformat()
            
            # 保存到Redis
            self.redis_client.setex(
                f"task:{task_id}",
                3600,  # 1小时过期
                json.dumps(task_data)
            )
            
            logger.info(f"任务提交成功: {task_id} -> {target_node}")
            return True
            
        except Exception as e:
            logger.error(f"任务提交失败: {str(e)}")
            return False
    
    async def get_task_status(self, task_id: str) -> Optional[Dict]:
        """
        获取任务状态
        
        Args:
            task_id: 任务ID
            
        Returns:
            任务状态信息
        """
        try:
            # 从Redis获取任务信息
            task_data = self.redis_client.get(f"task:{task_id}")
            if not task_data:
                return None
            
            task_info = json.loads(task_data)
            
            # 从K8s获取Pod状态
            pod_status = await self._get_pod_status(task_id)
            if pod_status:
                task_info.update(pod_status)
            
            # 检查任务结果
            result_info = await self._get_task_result(task_id)
            if result_info:
                task_info.update(result_info)
            
            return task_info
            
        except Exception as e:
            logger.error(f"获取任务状态失败: {str(e)}")
            return None
    
    async def cancel_task(self, task_id: str) -> bool:
        """
        取消任务
        
        Args:
            task_id: 任务ID
            
        Returns:
            取消是否成功
        """
        try:
            # 删除K8s Pod
            pod_deleted = await self._delete_task_pod(task_id)
            
            # 更新任务状态
            task_data = self.redis_client.get(f"task:{task_id}")
            if task_data:
                task_info = json.loads(task_data)
                task_info["status"] = "cancelled"
                task_info["cancelled_at"] = datetime.now().isoformat()
                
                self.redis_client.setex(
                    f"task:{task_id}",
                    3600,
                    json.dumps(task_info)
                )
            
            logger.info(f"任务取消成功: {task_id}")
            return pod_deleted
            
        except Exception as e:
            logger.error(f"任务取消失败: {str(e)}")
            return False
    
    async def retry_task(self, task_id: str) -> bool:
        """
        重试失败的任务
        
        Args:
            task_id: 任务ID
            
        Returns:
            重试是否成功
        """
        try:
            # 获取任务信息
            task_data = self.redis_client.get(f"task:{task_id}")
            if not task_data:
                logger.error(f"任务不存在: {task_id}")
                return False
            
            task_info = json.loads(task_data)
            
            # 检查重试次数
            retry_count = task_info.get("retry_count", 0)
            if retry_count >= self.max_retries:
                logger.error(f"任务重试次数已达上限: {task_id}")
                return False
            
            # 更新重试信息
            task_info["retry_count"] = retry_count + 1
            task_info["status"] = "retrying"
            task_info["retried_at"] = datetime.now().isoformat()
            
            # 重新提交任务
            target_node = task_info.get("assigned_node")
            success = await self.submit_task(task_id, task_info, target_node)
            
            if success:
                logger.info(f"任务重试成功: {task_id}, 重试次数: {retry_count + 1}")
            
            return success
            
        except Exception as e:
            logger.error(f"任务重试失败: {str(e)}")
            return False
    
    async def _create_task_pod(self, task_id: str, task_data: Dict, target_node: str) -> bool:
        """创建任务执行Pod"""
        try:
            # 根据任务类型选择镜像
            image_map = {
                "image_generation": "distributed-ai/stable-diffusion:latest",
                "text_generation": "distributed-ai/llama:latest"
            }
            
            image = image_map.get(task_data["task_type"], "distributed-ai/base:latest")
            
            # 创建Pod规格
            pod_spec = client.V1Pod(
                metadata=client.V1ObjectMeta(
                    name=f"task-{task_id}",
                    labels={
                        "app": "distributed-ai-task",
                        "task-id": task_id,
                        "task-type": task_data["task_type"],
                        "user-id": task_data["user_id"]
                    }
                ),
                spec=client.V1PodSpec(
                    node_name=target_node,
                    restart_policy="Never",
                    containers=[
                        client.V1Container(
                            name="task-executor",
                            image=image,
                            env=[
                                client.V1EnvVar(name="TASK_ID", value=task_id),
                                client.V1EnvVar(name="TASK_TYPE", value=task_data["task_type"]),
                                client.V1EnvVar(name="MODEL_NAME", value=task_data["model_name"]),
                                client.V1EnvVar(name="PROMPT", value=task_data["prompt"]),
                                client.V1EnvVar(name="PARAMETERS", value=json.dumps(task_data["parameters"])),
                                client.V1EnvVar(name="REDIS_HOST", value="redis-service"),
                                client.V1EnvVar(name="RABBITMQ_HOST", value="rabbitmq-service")
                            ],
                            resources=client.V1ResourceRequirements(
                                requests={
                                    "cpu": "1000m",
                                    "memory": "2Gi"
                                },
                                limits={
                                    "cpu": "4000m",
                                    "memory": "8Gi"
                                }
                            ),
                            volume_mounts=[
                                client.V1VolumeMount(
                                    name="model-cache",
                                    mount_path="/opt/models"
                                ),
                                client.V1VolumeMount(
                                    name="output-storage",
                                    mount_path="/opt/output"
                                )
                            ]
                        )
                    ],
                    volumes=[
                        client.V1Volume(
                            name="model-cache",
                            host_path=client.V1HostPathVolumeSource(
                                path="/opt/ai-models",
                                type="DirectoryOrCreate"
                            )
                        ),
                        client.V1Volume(
                            name="output-storage",
                            host_path=client.V1HostPathVolumeSource(
                                path="/opt/ai-output",
                                type="DirectoryOrCreate"
                            )
                        )
                    ]
                )
            )
            
            # 如果是GPU任务，添加GPU资源请求
            if task_data["task_type"] == "image_generation":
                pod_spec.spec.containers[0].resources.requests["nvidia.com/gpu"] = "1"
                pod_spec.spec.containers[0].resources.limits["nvidia.com/gpu"] = "1"
            
            # 创建Pod
            self.core_v1.create_namespaced_pod(
                namespace="default",
                body=pod_spec
            )
            
            logger.info(f"任务Pod创建成功: task-{task_id}")
            return True
            
        except Exception as e:
            logger.error(f"创建任务Pod失败: {str(e)}")
            return False
    
    async def _get_pod_status(self, task_id: str) -> Optional[Dict]:
        """获取Pod状态"""
        try:
            pod_name = f"task-{task_id}"
            pod = self.core_v1.read_namespaced_pod(
                name=pod_name,
                namespace="default"
            )
            
            # 解析Pod状态
            status_info = {
                "pod_phase": pod.status.phase,
                "pod_conditions": []
            }
            
            if pod.status.conditions:
                for condition in pod.status.conditions:
                    status_info["pod_conditions"].append({
                        "type": condition.type,
                        "status": condition.status,
                        "reason": condition.reason,
                        "message": condition.message
                    })
            
            # 映射Pod状态到任务状态
            if pod.status.phase == "Pending":
                status_info["status"] = "pending"
            elif pod.status.phase == "Running":
                status_info["status"] = "running"
                status_info["started_at"] = pod.status.start_time.isoformat() if pod.status.start_time else None
            elif pod.status.phase == "Succeeded":
                status_info["status"] = "completed"
                status_info["completed_at"] = datetime.now().isoformat()
            elif pod.status.phase == "Failed":
                status_info["status"] = "failed"
                status_info["failed_at"] = datetime.now().isoformat()
                
                # 获取失败原因
                if pod.status.container_statuses:
                    for container_status in pod.status.container_statuses:
                        if container_status.state.terminated:
                            status_info["failure_reason"] = container_status.state.terminated.reason
                            status_info["failure_message"] = container_status.state.terminated.message
            
            return status_info
            
        except client.exceptions.ApiException as e:
            if e.status == 404:
                return {"status": "not_found"}
            logger.error(f"获取Pod状态失败: {str(e)}")
            return None
        except Exception as e:
            logger.error(f"获取Pod状态失败: {str(e)}")
            return None
    
    async def _delete_task_pod(self, task_id: str) -> bool:
        """删除任务Pod"""
        try:
            pod_name = f"task-{task_id}"
            self.core_v1.delete_namespaced_pod(
                name=pod_name,
                namespace="default"
            )
            
            logger.info(f"任务Pod删除成功: {pod_name}")
            return True
            
        except client.exceptions.ApiException as e:
            if e.status == 404:
                logger.warning(f"Pod不存在: task-{task_id}")
                return True
            logger.error(f"删除任务Pod失败: {str(e)}")
            return False
        except Exception as e:
            logger.error(f"删除任务Pod失败: {str(e)}")
            return False
    
    async def _send_task_message(self, task_id: str, task_data: Dict, target_node: str):
        """发送任务消息到队列"""
        try:
            message = {
                "task_id": task_id,
                "task_type": task_data["task_type"],
                "model_name": task_data["model_name"],
                "prompt": task_data["prompt"],
                "parameters": task_data["parameters"],
                "target_node": target_node,
                "timestamp": datetime.now().isoformat()
            }
            
            self.rabbitmq_channel.basic_publish(
                exchange='',
                routing_key='task_queue',
                body=json.dumps(message),
                properties=pika.BasicProperties(
                    delivery_mode=2,  # 消息持久化
                    message_id=task_id
                )
            )
            
            logger.info(f"任务消息发送成功: {task_id}")
            
        except Exception as e:
            logger.error(f"发送任务消息失败: {str(e)}")
    
    async def _get_task_result(self, task_id: str) -> Optional[Dict]:
        """获取任务结果"""
        try:
            # 从Redis获取结果
            result_key = f"result:{task_id}"
            result_data = self.redis_client.get(result_key)
            
            if result_data:
                result_info = json.loads(result_data)
                
                # 处理图片结果
                if result_info.get("result_type") == "image":
                    result_info["result_url"] = f"/api/results/{task_id}/image"
                
                # 处理文本结果
                elif result_info.get("result_type") == "text":
                    result_info["result_url"] = f"/api/results/{task_id}/text"
                
                return result_info
            
            return None
            
        except Exception as e:
            logger.error(f"获取任务结果失败: {str(e)}")
            return None
    
    async def save_task_result(self, task_id: str, result_data: Dict) -> bool:
        """
        保存任务结果
        
        Args:
            task_id: 任务ID
            result_data: 结果数据
            
        Returns:
            保存是否成功
        """
        try:
            # 保存结果到Redis
            result_key = f"result:{task_id}"
            self.redis_client.setex(
                result_key,
                86400,  # 24小时过期
                json.dumps(result_data)
            )
            
            # 更新任务状态
            task_data = self.redis_client.get(f"task:{task_id}")
            if task_data:
                task_info = json.loads(task_data)
                task_info["status"] = "completed"
                task_info["completed_at"] = datetime.now().isoformat()
                task_info["result_available"] = True
                
                self.redis_client.setex(
                    f"task:{task_id}",
                    3600,
                    json.dumps(task_info)
                )
            
            logger.info(f"任务结果保存成功: {task_id}")
            return True
            
        except Exception as e:
            logger.error(f"保存任务结果失败: {str(e)}")
            return False
    
    async def get_task_result_data(self, task_id: str) -> Optional[bytes]:
        """获取任务结果数据"""
        try:
            result_info = await self._get_task_result(task_id)
            if not result_info:
                return None
            
            # 如果是图片结果
            if result_info.get("result_type") == "image":
                image_data = result_info.get("image_data")
                if image_data:
                    return base64.b64decode(image_data)
            
            # 如果是文本结果
            elif result_info.get("result_type") == "text":
                text_data = result_info.get("text_data")
                if text_data:
                    return text_data.encode('utf-8')
            
            return None
            
        except Exception as e:
            logger.error(f"获取任务结果数据失败: {str(e)}")
            return None
    
    async def _start_task_monitor(self):
        """启动任务监控"""
        while True:
            try:
                await self._check_task_timeouts()
                await self._cleanup_completed_tasks()
                await asyncio.sleep(60)  # 每分钟检查一次
            except Exception as e:
                logger.error(f"任务监控异常: {str(e)}")
                await asyncio.sleep(60)
    
    async def _check_task_timeouts(self):
        """检查任务超时"""
        try:
            # 获取所有运行中的任务
            task_keys = self.redis_client.keys("task:*")
            
            for key in task_keys:
                task_data = self.redis_client.get(key)
                if task_data:
                    task_info = json.loads(task_data)
                    
                    # 检查运行中的任务是否超时
                    if task_info.get("status") == "running":
                        started_at = task_info.get("started_at")
                        if started_at:
                            start_time = datetime.fromisoformat(started_at)
                            if datetime.now() - start_time > timedelta(seconds=self.task_timeout):
                                logger.warning(f"任务超时: {task_info['task_id']}")
                                await self._handle_task_timeout(task_info["task_id"])
            
        except Exception as e:
            logger.error(f"检查任务超时失败: {str(e)}")
    
    async def _handle_task_timeout(self, task_id: str):
        """处理任务超时"""
        try:
            # 取消超时的任务
            await self.cancel_task(task_id)
            
            # 更新任务状态为超时
            task_data = self.redis_client.get(f"task:{task_id}")
            if task_data:
                task_info = json.loads(task_data)
                task_info["status"] = "timeout"
                task_info["timeout_at"] = datetime.now().isoformat()
                
                self.redis_client.setex(
                    f"task:{task_id}",
                    3600,
                    json.dumps(task_info)
                )
            
            logger.info(f"任务超时处理完成: {task_id}")
            
        except Exception as e:
            logger.error(f"处理任务超时失败: {str(e)}")
    
    async def _cleanup_completed_tasks(self):
        """清理已完成的任务"""
        try:
            # 清理24小时前完成的任务
            cutoff_time = datetime.now() - timedelta(hours=24)
            task_keys = self.redis_client.keys("task:*")
            
            for key in task_keys:
                task_data = self.redis_client.get(key)
                if task_data:
                    task_info = json.loads(task_data)
                    
                    # 检查已完成的任务
                    if task_info.get("status") in ["completed", "failed", "cancelled", "timeout"]:
                        completed_at = task_info.get("completed_at") or task_info.get("failed_at") or task_info.get("cancelled_at") or task_info.get("timeout_at")
                        
                        if completed_at:
                            completion_time = datetime.fromisoformat(completed_at)
                            if completion_time < cutoff_time:
                                # 删除任务记录
                                self.redis_client.delete(key)
                                
                                # 删除结果数据
                                result_key = f"result:{task_info['task_id']}"
                                self.redis_client.delete(result_key)
                                
                                logger.info(f"清理已完成任务: {task_info['task_id']}")
            
        except Exception as e:
            logger.error(f"清理已完成任务失败: {str(e)}")
    
    async def get_task_statistics(self) -> Dict:
        """获取任务统计信息"""
        try:
            stats = {
                "total_tasks": 0,
                "pending_tasks": 0,
                "running_tasks": 0,
                "completed_tasks": 0,
                "failed_tasks": 0,
                "cancelled_tasks": 0,
                "timeout_tasks": 0,
                "task_types": {},
                "average_execution_time": 0
            }
            
            task_keys = self.redis_client.keys("task:*")
            execution_times = []
            
            for key in task_keys:
                task_data = self.redis_client.get(key)
                if task_data:
                    task_info = json.loads(task_data)
                    stats["total_tasks"] += 1
                    
                    # 统计状态
                    status = task_info.get("status", "unknown")
                    if status == "pending":
                        stats["pending_tasks"] += 1
                    elif status == "running":
                        stats["running_tasks"] += 1
                    elif status == "completed":
                        stats["completed_tasks"] += 1
                        
                        # 计算执行时间
                        started_at = task_info.get("started_at")
                        completed_at = task_info.get("completed_at")
                        if started_at and completed_at:
                            start_time = datetime.fromisoformat(started_at)
                            end_time = datetime.fromisoformat(completed_at)
                            execution_time = (end_time - start_time).total_seconds()
                            execution_times.append(execution_time)
                    elif status == "failed":
                        stats["failed_tasks"] += 1
                    elif status == "cancelled":
                        stats["cancelled_tasks"] += 1
                    elif status == "timeout":
                        stats["timeout_tasks"] += 1
                    
                    # 统计任务类型
                    task_type = task_info.get("task_type", "unknown")
                    stats["task_types"][task_type] = stats["task_types"].get(task_type, 0) + 1
            
            # 计算平均执行时间
            if execution_times:
                stats["average_execution_time"] = sum(execution_times) / len(execution_times)
            
            return stats
            
        except Exception as e:
            logger.error(f"获取任务统计失败: {str(e)}")
            return {}

if __name__ == "__main__":
    # 测试任务控制器
    async def test_task_controller():
        controller = TaskController()
        
        # 使用实际的任务数据结构进行测试
        task_id = f"test-task-{uuid.uuid4().hex[:8]}"
        task_data = {
            "task_id": task_id,
            "task_type": "image_generation",
            "model_name": "stable-diffusion-v1-5",
            "prompt": "a beautiful sunset over mountains",
            "parameters": {
                "width": 512,
                "height": 512,
                "steps": 20,
                "guidance_scale": 7.5,
                "seed": -1
            },
            "user_id": "test_user",
            "priority": 5,
            "timeout": 300
        }
        
        # 提交任务
        success = await controller.submit_task(task_id, task_data, "test-node-1")
        print(f"任务提交: {success}")
        
        if success:
            # 获取任务状态
            await asyncio.sleep(2)
            status = await controller.get_task_status(task_id)
            print(f"任务状态: {status}")
            
            # 获取统计信息
            stats = await controller.get_task_statistics()
            print(f"任务统计: {stats}")
    
    asyncio.run(test_task_controller())