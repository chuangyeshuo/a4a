"""
自定义调度器模块

实现基于多因子的智能任务调度算法：
- 节点资源负载
- 网络延迟
- 硬件亲和性
- 任务优先级
"""

import asyncio
import logging
from typing import Dict, List, Optional, Tuple
from datetime import datetime, timedelta
import json
import math

from kubernetes import client
import redis
import psutil

from ..controller.node_controller import NodeController

logger = logging.getLogger(__name__)

class SchedulingScore:
    """调度评分类"""
    
    def __init__(self, node_id: str, score: float, reasons: List[str]):
        self.node_id = node_id
        self.score = score
        self.reasons = reasons
    
    def __lt__(self, other):
        return self.score < other.score
    
    def __repr__(self):
        return f"SchedulingScore(node={self.node_id}, score={self.score:.2f})"

class CustomScheduler:
    """自定义调度器类"""
    
    def __init__(self):
        self.node_controller = NodeController()
        self.redis_client = redis.Redis(host='localhost', port=6379, db=0)
        
        # 调度权重配置
        self.weights = {
            "resource": 0.4,      # 资源权重
            "latency": 0.3,       # 延迟权重
            "affinity": 0.2,      # 亲和性权重
            "priority": 0.1       # 优先级权重
        }
        
        # 资源阈值配置
        self.resource_thresholds = {
            "cpu_max": 0.8,       # CPU最大使用率
            "memory_max": 0.7,    # 内存最大使用率
            "gpu_memory_max": 0.5 # GPU显存最大使用率
        }
        
        logger.info("自定义调度器初始化完成")
    
    async def schedule_task(self, task_request) -> Optional[str]:
        """
        调度任务到最合适的节点
        
        Args:
            task_request: 任务请求对象
            
        Returns:
            选中的节点ID，如果没有合适节点则返回None
        """
        try:
            # 获取所有可用节点
            available_nodes = await self._get_available_nodes(task_request)
            if not available_nodes:
                logger.warning("没有可用节点")
                return None
            
            # 计算每个节点的调度评分
            node_scores = []
            for node in available_nodes:
                score = await self._calculate_node_score(node, task_request)
                node_scores.append(score)
            
            # 按评分排序，选择最高分的节点
            node_scores.sort(reverse=True)
            selected_node = node_scores[0]
            
            logger.info(f"任务调度完成: {task_request.task_type} -> {selected_node.node_id}")
            logger.debug(f"调度评分: {selected_node}")
            
            # 更新节点负载信息
            await self._update_node_load(selected_node.node_id, task_request)
            
            return selected_node.node_id
            
        except Exception as e:
            logger.error(f"任务调度失败: {str(e)}")
            return None
    
    async def _get_available_nodes(self, task_request) -> List[Dict]:
        """获取可用节点列表"""
        try:
            # 获取所有节点
            all_nodes = await self.node_controller.list_nodes()
            available_nodes = []
            
            for node in all_nodes:
                # 检查节点状态
                if node["status"] != "Ready":
                    continue
                
                # 检查硬件要求
                if not self._check_hardware_requirements(node, task_request):
                    continue
                
                # 检查资源可用性
                if not await self._check_resource_availability(node, task_request):
                    continue
                
                available_nodes.append(node)
            
            logger.info(f"找到 {len(available_nodes)} 个可用节点")
            return available_nodes
            
        except Exception as e:
            logger.error(f"获取可用节点失败: {str(e)}")
            return []
    
    def _check_hardware_requirements(self, node: Dict, task_request) -> bool:
        """检查硬件要求"""
        try:
            node_labels = node.get("labels", {})
            
            # 检查任务类型对硬件的要求
            if task_request.task_type == "image_generation":
                # 生图任务需要GPU
                if "hardware" not in node_labels or "gpu" not in node_labels["hardware"]:
                    return False
                
                # 检查GPU显存要求
                gpu_memory = node.get("resources", {}).get("gpu_memory", 0)
                if gpu_memory < 6:  # 至少6GB显存
                    return False
            
            elif task_request.task_type == "text_generation":
                # 文本生成可以使用CPU或GPU，优先选择GPU节点以提高性能
                if "gpu" in node.get("capabilities", []):
                    score += 20  # GPU节点加分
                elif node.get("resources", {}).get("cpu_cores", 0) >= 8:
                    score += 10  # 高性能CPU节点加分
            
            # 检查模型特定要求
            model_requirements = self._get_model_requirements(task_request.model_name)
            if model_requirements:
                if not self._check_model_compatibility(node, model_requirements):
                    return False
            
            return True
            
        except Exception as e:
            logger.error(f"检查硬件要求失败: {str(e)}")
            return False
    
    async def _check_resource_availability(self, node: Dict, task_request) -> bool:
        """检查资源可用性"""
        try:
            # 获取节点当前资源使用情况
            resource_usage = await self._get_node_resource_usage(node["node_id"])
            
            # 检查CPU使用率
            if resource_usage.get("cpu_usage", 0) > self.resource_thresholds["cpu_max"]:
                return False
            
            # 检查内存使用率
            if resource_usage.get("memory_usage", 0) > self.resource_thresholds["memory_max"]:
                return False
            
            # 检查GPU显存使用率（如果需要GPU）
            if task_request.task_type == "image_generation":
                gpu_usage = resource_usage.get("gpu_memory_usage", 0)
                if gpu_usage > self.resource_thresholds["gpu_memory_max"]:
                    return False
            
            return True
            
        except Exception as e:
            logger.error(f"检查资源可用性失败: {str(e)}")
            return False
    
    async def _calculate_node_score(self, node: Dict, task_request) -> SchedulingScore:
        """计算节点调度评分"""
        try:
            reasons = []
            total_score = 0.0
            
            # 1. 资源评分
            resource_score = await self._calculate_resource_score(node, task_request)
            total_score += resource_score * self.weights["resource"]
            reasons.append(f"资源评分: {resource_score:.2f}")
            
            # 2. 延迟评分
            latency_score = await self._calculate_latency_score(node, task_request)
            total_score += latency_score * self.weights["latency"]
            reasons.append(f"延迟评分: {latency_score:.2f}")
            
            # 3. 亲和性评分
            affinity_score = self._calculate_affinity_score(node, task_request)
            total_score += affinity_score * self.weights["affinity"]
            reasons.append(f"亲和性评分: {affinity_score:.2f}")
            
            # 4. 优先级评分
            priority_score = self._calculate_priority_score(node, task_request)
            total_score += priority_score * self.weights["priority"]
            reasons.append(f"优先级评分: {priority_score:.2f}")
            
            return SchedulingScore(node["node_id"], total_score, reasons)
            
        except Exception as e:
            logger.error(f"计算节点评分失败: {str(e)}")
            return SchedulingScore(node["node_id"], 0.0, ["评分计算失败"])
    
    async def _calculate_resource_score(self, node: Dict, task_request) -> float:
        """计算资源评分（0-100）"""
        try:
            # 获取节点资源使用情况
            resource_usage = await self._get_node_resource_usage(node["node_id"])
            
            # CPU评分（使用率越低评分越高）
            cpu_usage = resource_usage.get("cpu_usage", 0)
            cpu_score = max(0, 100 - cpu_usage * 100)
            
            # 内存评分
            memory_usage = resource_usage.get("memory_usage", 0)
            memory_score = max(0, 100 - memory_usage * 100)
            
            # GPU评分（如果需要）
            gpu_score = 100
            if task_request.task_type == "image_generation":
                gpu_usage = resource_usage.get("gpu_memory_usage", 0)
                gpu_score = max(0, 100 - gpu_usage * 100)
            
            # 综合资源评分
            resource_score = (cpu_score + memory_score + gpu_score) / 3
            return resource_score
            
        except Exception as e:
            logger.error(f"计算资源评分失败: {str(e)}")
            return 0.0
    
    async def _calculate_latency_score(self, node: Dict, task_request) -> float:
        """计算延迟评分（0-100）"""
        try:
            # 获取节点网络延迟信息
            latency_info = await self._get_node_latency(node["node_id"])
            
            # 基础延迟评分（延迟越低评分越高）
            base_latency = latency_info.get("base_latency", 50)  # 默认50ms
            latency_score = max(0, 100 - base_latency)
            
            # 区域亲和性加分
            user_region = task_request.parameters.get("user_region", "unknown")
            node_region = node.get("labels", {}).get("region", "unknown")
            if user_region == node_region:
                latency_score += 20  # 同区域加分
            
            return min(100, latency_score)
            
        except Exception as e:
            logger.error(f"计算延迟评分失败: {str(e)}")
            return 50.0  # 默认中等评分
    
    def _calculate_affinity_score(self, node: Dict, task_request) -> float:
        """计算亲和性评分（0-100）"""
        try:
            score = 50.0  # 基础分
            node_labels = node.get("labels", {})
            
            # 模型亲和性
            if f"model-{task_request.model_name}" in node_labels:
                score += 30  # 节点已缓存该模型
            
            # 任务类型亲和性
            if f"task-{task_request.task_type}" in node_labels:
                score += 20  # 节点擅长该任务类型
            
            # 用户亲和性（同一用户的任务倾向于调度到同一节点）
            recent_tasks = self._get_user_recent_tasks(task_request.user_id)
            for task in recent_tasks:
                if task.get("assigned_node") == node["node_id"]:
                    score += 10
                    break
            
            return min(100, score)
            
        except Exception as e:
            logger.error(f"计算亲和性评分失败: {str(e)}")
            return 50.0
    
    def _calculate_priority_score(self, node: Dict, task_request) -> float:
        """计算优先级评分（0-100）"""
        try:
            # 基于任务优先级的评分
            priority_score = task_request.priority * 10  # 1-10 -> 10-100
            
            # 节点负载调整
            node_load = self._get_node_current_load(node["node_id"])
            if node_load < 0.3:  # 低负载节点
                priority_score += 10
            elif node_load > 0.7:  # 高负载节点
                priority_score -= 10
            
            return max(0, min(100, priority_score))
            
        except Exception as e:
            logger.error(f"计算优先级评分失败: {str(e)}")
            return 50.0
    
    async def _get_node_resource_usage(self, node_id: str) -> Dict:
        """获取节点资源使用情况"""
        try:
            # 从Redis缓存获取
            cache_key = f"node_metrics:{node_id}"
            cached_data = self.redis_client.get(cache_key)
            
            if cached_data:
                return json.loads(cached_data)
            
            # 如果缓存没有，返回默认值
            return {
                "cpu_usage": 0.5,
                "memory_usage": 0.5,
                "gpu_memory_usage": 0.3,
                "timestamp": datetime.now().isoformat()
            }
            
        except Exception as e:
            logger.error(f"获取节点资源使用情况失败: {str(e)}")
            return {}
    
    async def _get_node_latency(self, node_id: str) -> Dict:
        """获取节点网络延迟信息"""
        try:
            # 从Redis获取延迟信息
            cache_key = f"node_latency:{node_id}"
            cached_data = self.redis_client.get(cache_key)
            
            if cached_data:
                return json.loads(cached_data)
            
            # 默认延迟信息
            return {
                "base_latency": 30,  # 30ms
                "last_update": datetime.now().isoformat()
            }
            
        except Exception as e:
            logger.error(f"获取节点延迟信息失败: {str(e)}")
            return {"base_latency": 50}
    
    def _get_model_requirements(self, model_name: str) -> Optional[Dict]:
        """获取模型硬件要求"""
        model_requirements = {
            "stable-diffusion-v1-5": {
                "min_gpu_memory": 6,
                "preferred_gpu": "nvidia",
                "min_cpu_cores": 4
            },
            "llama-2-7b": {
                "min_gpu_memory": 8,
                "preferred_gpu": "nvidia",
                "min_cpu_cores": 8
            }
        }
        return model_requirements.get(model_name)
    
    def _check_model_compatibility(self, node: Dict, requirements: Dict) -> bool:
        """检查模型兼容性"""
        try:
            resources = node.get("resources", {})
            
            # 检查GPU显存
            if "min_gpu_memory" in requirements:
                gpu_memory = resources.get("gpu_memory", 0)
                if gpu_memory < requirements["min_gpu_memory"]:
                    return False
            
            # 检查CPU核心数
            if "min_cpu_cores" in requirements:
                cpu_cores = resources.get("cpu_cores", 0)
                if cpu_cores < requirements["min_cpu_cores"]:
                    return False
            
            return True
            
        except Exception as e:
            logger.error(f"检查模型兼容性失败: {str(e)}")
            return False
    
    def _get_user_recent_tasks(self, user_id: str, hours: int = 24) -> List[Dict]:
        """获取用户最近的任务"""
        try:
            # 从Redis获取用户最近任务
            task_keys = self.redis_client.keys(f"task:*")
            recent_tasks = []
            
            cutoff_time = datetime.now() - timedelta(hours=hours)
            
            for key in task_keys:
                task_data = self.redis_client.get(key)
                if task_data:
                    task_info = json.loads(task_data)
                    if (task_info.get("user_id") == user_id and 
                        datetime.fromisoformat(task_info.get("created_at", "")) > cutoff_time):
                        recent_tasks.append(task_info)
            
            return recent_tasks
            
        except Exception as e:
            logger.error(f"获取用户最近任务失败: {str(e)}")
            return []
    
    def _get_node_current_load(self, node_id: str) -> float:
        """获取节点当前负载"""
        try:
            # 从Redis获取节点当前运行的任务数
            running_tasks = 0
            task_keys = self.redis_client.keys("task:*")
            
            for key in task_keys:
                task_data = self.redis_client.get(key)
                if task_data:
                    task_info = json.loads(task_data)
                    if (task_info.get("assigned_node") == node_id and 
                        task_info.get("status") == "running"):
                        running_tasks += 1
            
            # 假设每个节点最多同时运行4个任务
            max_concurrent_tasks = 4
            return min(1.0, running_tasks / max_concurrent_tasks)
            
        except Exception as e:
            logger.error(f"获取节点当前负载失败: {str(e)}")
            return 0.5
    
    async def _update_node_load(self, node_id: str, task_request):
        """更新节点负载信息"""
        try:
            # 更新节点负载统计
            load_key = f"node_load:{node_id}"
            current_load = self.redis_client.get(load_key)
            
            if current_load:
                load_data = json.loads(current_load)
            else:
                load_data = {"running_tasks": 0, "total_assigned": 0}
            
            load_data["running_tasks"] += 1
            load_data["total_assigned"] += 1
            load_data["last_assignment"] = datetime.now().isoformat()
            
            self.redis_client.setex(load_key, 3600, json.dumps(load_data))
            
        except Exception as e:
            logger.error(f"更新节点负载失败: {str(e)}")
    
    async def get_scheduling_stats(self) -> Dict:
        """获取调度统计信息"""
        try:
            stats = {
                "total_scheduled": 0,
                "successful_schedules": 0,
                "failed_schedules": 0,
                "node_utilization": {},
                "average_scheduling_time": 0
            }
            
            # 从Redis获取调度统计
            try:
                # 获取调度历史统计
                schedule_history = await self.redis_client.lrange("schedule_history", 0, 999)
                
                # 统计调度成功率
                total_schedules = len(schedule_history)
                successful_schedules = 0
                failed_schedules = 0
                
                for record in schedule_history:
                    try:
                        data = json.loads(record)
                        if data.get("status") == "success":
                            successful_schedules += 1
                        else:
                            failed_schedules += 1
                    except:
                        continue
                
                # 计算平均调度时间
                schedule_times = []
                for record in schedule_history[-100:]:  # 最近100次调度
                    try:
                        data = json.loads(record)
                        if "schedule_time" in data:
                            schedule_times.append(data["schedule_time"])
                    except:
                        continue
                
                avg_schedule_time = sum(schedule_times) / len(schedule_times) if schedule_times else 0
                
                # 获取节点负载分布
                node_loads = {}
                for node_id in self.node_manager.get_active_nodes():
                    load_key = f"node_load:{node_id}"
                    load_data = await self.redis_client.get(load_key)
                    if load_data:
                        try:
                            load_info = json.loads(load_data)
                            node_loads[node_id] = load_info
                        except:
                            continue
                
                # 更新统计信息
                stats.update({
                    "total_schedules": total_schedules,
                    "successful_schedules": successful_schedules,
                    "failed_schedules": failed_schedules,
                    "success_rate": (successful_schedules / total_schedules * 100) if total_schedules > 0 else 0,
                    "avg_schedule_time": avg_schedule_time,
                    "node_loads": node_loads,
                    "active_nodes_count": len(self.node_manager.get_active_nodes())
                })
                
            except Exception as e:
                logger.error(f"获取Redis调度统计失败: {e}")
            
            return stats
            
        except Exception as e:
            logger.error(f"获取调度统计失败: {str(e)}")
            return {}

if __name__ == "__main__":
    # 测试调度器
    async def test_scheduler():
        scheduler = CustomScheduler()
        
        # 使用实际的任务请求数据结构进行测试
        class TaskRequest:
            def __init__(self):
                self.task_id = "test-task-001"
                self.task_type = "image_generation"
                self.model_name = "stable-diffusion-v1-5"
                self.priority = 5
                self.user_id = "test_user"
                self.parameters = {
                    "user_region": "shanghai",
                    "width": 512,
                    "height": 512,
                    "steps": 20,
                    "guidance_scale": 7.5
                }
                self.resource_requirements = {
                    "cpu": 2,
                    "memory": 4096,
                    "gpu": 1,
                    "gpu_memory": 6144
                }
                self.constraints = {
                    "region": "shanghai",
                    "hardware": "gpu-nvidia"
                }
                self.timeout = 300
        
        task_request = TaskRequest()
        
        try:
            selected_node = await scheduler.schedule_task(task_request)
            print(f"选中节点: {selected_node}")
            
            # 获取调度统计
            stats = await scheduler.get_scheduling_statistics()
            print(f"调度统计: {stats}")
            
        except Exception as e:
            print(f"测试失败: {str(e)}")
            import traceback
            print(f"详细错误: {traceback.format_exc()}")
    
    asyncio.run(test_scheduler())