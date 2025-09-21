"""
API服务器模块

提供分布式AI服务的RESTful API接口，包括：
- 任务管理
- 节点管理
- 模型管理
- 监控数据
"""

import asyncio
import logging
from typing import Dict, List, Optional
from datetime import datetime

from fastapi import FastAPI, HTTPException, Depends, BackgroundTasks
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel, Field
import uvicorn
from kubernetes import client, config
import redis
import json

from ..scheduler.scheduler import CustomScheduler
from ..controller.node_controller import NodeController
from ..controller.task_controller import TaskController

# 配置日志
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# 数据模型
class TaskRequest(BaseModel):
    """AI任务请求模型"""
    task_type: str = Field(..., description="任务类型：image_generation, text_generation")
    prompt: str = Field(..., description="任务提示词")
    model_name: str = Field(..., description="使用的AI模型名称")
    parameters: Dict = Field(default_factory=dict, description="模型参数")
    priority: int = Field(default=1, description="任务优先级 1-10")
    user_id: str = Field(..., description="用户ID")

class TaskResponse(BaseModel):
    """AI任务响应模型"""
    task_id: str
    status: str
    created_at: datetime
    estimated_time: Optional[int] = None
    assigned_node: Optional[str] = None

class NodeInfo(BaseModel):
    """节点信息模型"""
    node_id: str
    node_name: str
    status: str
    resources: Dict
    labels: Dict
    last_heartbeat: datetime

class APIServer:
    """API服务器类"""
    
    def __init__(self, config_path: str = "config.yaml"):
        self.app = FastAPI(
            title="分布式AI服务API",
            description="基于K8s的分布式AI服务部署方案API",
            version="1.0.0"
        )
        
        # 初始化组件
        self.scheduler = CustomScheduler()
        self.node_controller = NodeController()
        self.task_controller = TaskController()
        
        # 初始化Redis连接
        self.redis_client = redis.Redis(host='localhost', port=6379, db=0)
        
        # 初始化K8s客户端
        try:
            config.load_incluster_config()
        except:
            config.load_kube_config()
        self.k8s_client = client.ApiClient()
        
        # 配置CORS
        self.app.add_middleware(
            CORSMiddleware,
            allow_origins=["*"],
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )
        
        # 注册路由
        self._register_routes()
        
        # 安全认证
        self.security = HTTPBearer()
    
    def _register_routes(self):
        """注册API路由"""
        
        @self.app.get("/")
        async def root():
            return {"message": "分布式AI服务API", "version": "1.0.0"}
        
        @self.app.get("/health")
        async def health_check():
            """健康检查"""
            return {
                "status": "healthy",
                "timestamp": datetime.now(),
                "components": {
                    "api_server": "running",
                    "scheduler": "running",
                    "redis": "connected" if self.redis_client.ping() else "disconnected"
                }
            }
        
        @self.app.post("/tasks", response_model=TaskResponse)
        async def create_task(
            task_request: TaskRequest,
            background_tasks: BackgroundTasks,
            credentials: HTTPAuthorizationCredentials = Depends(self.security)
        ):
            """创建AI任务"""
            try:
                # 验证用户权限
                if not self._verify_token(credentials.credentials):
                    raise HTTPException(status_code=401, detail="无效的认证令牌")
                
                # 生成任务ID
                task_id = f"task-{datetime.now().strftime('%Y%m%d%H%M%S')}-{task_request.user_id}"
                
                # 调度任务到合适的节点
                selected_node = await self.scheduler.schedule_task(task_request)
                if not selected_node:
                    raise HTTPException(status_code=503, detail="暂无可用节点")
                
                # 创建任务记录
                task_data = {
                    "task_id": task_id,
                    "task_type": task_request.task_type,
                    "prompt": task_request.prompt,
                    "model_name": task_request.model_name,
                    "parameters": task_request.parameters,
                    "priority": task_request.priority,
                    "user_id": task_request.user_id,
                    "status": "pending",
                    "assigned_node": selected_node,
                    "created_at": datetime.now().isoformat(),
                    "estimated_time": self._estimate_task_time(task_request)
                }
                
                # 保存到Redis
                self.redis_client.setex(
                    f"task:{task_id}", 
                    3600,  # 1小时过期
                    json.dumps(task_data)
                )
                
                # 异步提交任务到K8s
                background_tasks.add_task(
                    self.task_controller.submit_task,
                    task_id,
                    task_data,
                    selected_node
                )
                
                logger.info(f"任务创建成功: {task_id}, 分配节点: {selected_node}")
                
                return TaskResponse(
                    task_id=task_id,
                    status="pending",
                    created_at=datetime.now(),
                    estimated_time=task_data["estimated_time"],
                    assigned_node=selected_node
                )
                
            except Exception as e:
                logger.error(f"创建任务失败: {str(e)}")
                raise HTTPException(status_code=500, detail=f"创建任务失败: {str(e)}")
        
        @self.app.get("/tasks/{task_id}")
        async def get_task_status(
            task_id: str,
            credentials: HTTPAuthorizationCredentials = Depends(self.security)
        ):
            """获取任务状态"""
            try:
                if not self._verify_token(credentials.credentials):
                    raise HTTPException(status_code=401, detail="无效的认证令牌")
                
                # 从Redis获取任务信息
                task_data = self.redis_client.get(f"task:{task_id}")
                if not task_data:
                    raise HTTPException(status_code=404, detail="任务不存在")
                
                task_info = json.loads(task_data)
                
                # 从K8s获取最新状态
                pod_status = await self.task_controller.get_task_status(task_id)
                if pod_status:
                    task_info["status"] = pod_status["status"]
                    task_info["progress"] = pod_status.get("progress", 0)
                    task_info["result_url"] = pod_status.get("result_url")
                
                return task_info
                
            except HTTPException:
                raise
            except Exception as e:
                logger.error(f"获取任务状态失败: {str(e)}")
                raise HTTPException(status_code=500, detail=f"获取任务状态失败: {str(e)}")
        
        @self.app.delete("/tasks/{task_id}")
        async def cancel_task(
            task_id: str,
            credentials: HTTPAuthorizationCredentials = Depends(self.security)
        ):
            """取消任务"""
            try:
                if not self._verify_token(credentials.credentials):
                    raise HTTPException(status_code=401, detail="无效的认证令牌")
                
                # 取消K8s中的Pod
                success = await self.task_controller.cancel_task(task_id)
                if not success:
                    raise HTTPException(status_code=404, detail="任务不存在或已完成")
                
                # 更新Redis中的状态
                task_data = self.redis_client.get(f"task:{task_id}")
                if task_data:
                    task_info = json.loads(task_data)
                    task_info["status"] = "cancelled"
                    self.redis_client.setex(f"task:{task_id}", 3600, json.dumps(task_info))
                
                logger.info(f"任务取消成功: {task_id}")
                return {"message": "任务已取消", "task_id": task_id}
                
            except HTTPException:
                raise
            except Exception as e:
                logger.error(f"取消任务失败: {str(e)}")
                raise HTTPException(status_code=500, detail=f"取消任务失败: {str(e)}")
        
        @self.app.get("/nodes", response_model=List[NodeInfo])
        async def list_nodes(
            credentials: HTTPAuthorizationCredentials = Depends(self.security)
        ):
            """获取节点列表"""
            try:
                if not self._verify_token(credentials.credentials):
                    raise HTTPException(status_code=401, detail="无效的认证令牌")
                
                nodes = await self.node_controller.list_nodes()
                return [
                    NodeInfo(
                        node_id=node["node_id"],
                        node_name=node["node_name"],
                        status=node["status"],
                        resources=node["resources"],
                        labels=node["labels"],
                        last_heartbeat=datetime.fromisoformat(node["last_heartbeat"])
                    )
                    for node in nodes
                ]
                
            except HTTPException:
                raise
            except Exception as e:
                logger.error(f"获取节点列表失败: {str(e)}")
                raise HTTPException(status_code=500, detail=f"获取节点列表失败: {str(e)}")
        
        @self.app.get("/nodes/{node_id}")
        async def get_node_info(
            node_id: str,
            credentials: HTTPAuthorizationCredentials = Depends(self.security)
        ):
            """获取节点详细信息"""
            try:
                if not self._verify_token(credentials.credentials):
                    raise HTTPException(status_code=401, detail="无效的认证令牌")
                
                node_info = await self.node_controller.get_node_info(node_id)
                if not node_info:
                    raise HTTPException(status_code=404, detail="节点不存在")
                
                return node_info
                
            except HTTPException:
                raise
            except Exception as e:
                logger.error(f"获取节点信息失败: {str(e)}")
                raise HTTPException(status_code=500, detail=f"获取节点信息失败: {str(e)}")
        
        @self.app.get("/metrics")
        async def get_metrics():
            """获取系统指标"""
            try:
                # 获取集群指标
                cluster_metrics = await self._get_cluster_metrics()
                return cluster_metrics
                
            except Exception as e:
                logger.error(f"获取指标失败: {str(e)}")
                raise HTTPException(status_code=500, detail=f"获取指标失败: {str(e)}")
    
    def _verify_token(self, token: str) -> bool:
        """验证JWT令牌"""
        try:
            import jwt
            from datetime import datetime
            
            # JWT密钥（生产环境应从配置文件或环境变量获取）
            jwt_secret = os.getenv('JWT_SECRET', 'your-jwt-secret-key')
            jwt_algorithm = os.getenv('JWT_ALGORITHM', 'HS256')
            
            # 解码JWT令牌
            payload = jwt.decode(token, jwt_secret, algorithms=[jwt_algorithm])
            
            # 检查令牌是否过期
            if 'exp' in payload:
                exp_timestamp = payload['exp']
                if datetime.utcnow().timestamp() > exp_timestamp:
                    logger.warning("JWT令牌已过期")
                    return False
            
            # 检查必需的字段
            required_fields = ['user_id', 'username']
            for field in required_fields:
                if field not in payload:
                    logger.warning(f"JWT令牌缺少必需字段: {field}")
                    return False
            
            # 可以在这里添加更多验证逻辑，如检查用户是否仍然有效等
            logger.debug(f"JWT令牌验证成功，用户: {payload.get('username')}")
            return True
            
        except jwt.ExpiredSignatureError:
            logger.warning("JWT令牌已过期")
            return False
        except jwt.InvalidTokenError as e:
            logger.warning(f"JWT令牌无效: {e}")
            return False
        except Exception as e:
            logger.error(f"JWT令牌验证异常: {e}")
            return False
    
    def _estimate_task_time(self, task_request: TaskRequest) -> int:
        """估算任务执行时间（秒）"""
        base_time = {
            "image_generation": 30,
            "text_generation": 15
        }
        return base_time.get(task_request.task_type, 60)
    
    async def _get_cluster_metrics(self) -> Dict:
        """获取集群指标"""
        try:
            # 获取节点数量和状态
            nodes = await self.node_controller.list_nodes()
            online_nodes = len([n for n in nodes if n["status"] == "Ready"])
            total_nodes = len(nodes)
            
            # 获取任务统计
            task_keys = self.redis_client.keys("task:*")
            total_tasks = len(task_keys)
            
            running_tasks = 0
            completed_tasks = 0
            failed_tasks = 0
            
            for key in task_keys:
                task_data = self.redis_client.get(key)
                if task_data:
                    task_info = json.loads(task_data)
                    status = task_info.get("status", "unknown")
                    if status == "running":
                        running_tasks += 1
                    elif status == "completed":
                        completed_tasks += 1
                    elif status == "failed":
                        failed_tasks += 1
            
            return {
                "cluster": {
                    "total_nodes": total_nodes,
                    "online_nodes": online_nodes,
                    "offline_nodes": total_nodes - online_nodes
                },
                "tasks": {
                    "total": total_tasks,
                    "running": running_tasks,
                    "completed": completed_tasks,
                    "failed": failed_tasks
                },
                "timestamp": datetime.now().isoformat()
            }
            
        except Exception as e:
            logger.error(f"获取集群指标失败: {str(e)}")
            return {}
    
    async def start_server(self, host: str = "0.0.0.0", port: int = 8080):
        """启动API服务器"""
        logger.info(f"启动API服务器: {host}:{port}")
        config = uvicorn.Config(
            app=self.app,
            host=host,
            port=port,
            log_level="info"
        )
        server = uvicorn.Server(config)
        await server.serve()

# 创建全局API服务器实例
api_server = APIServer()

if __name__ == "__main__":
    asyncio.run(api_server.start_server())