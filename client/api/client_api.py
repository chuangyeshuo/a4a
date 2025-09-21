'''
Author: lucklidi@126.com
Date: 2025-09-21 10:15:21
LastEditTime: 2025-09-21 11:05:33
LastEditors: lucklidi@126.com
Description: 
Copyright (c) 2025 by lucklidi, All Rights Reserved. 
'''
"""
客户端API服务

提供用户友好的API接口：
- AI任务提交和管理
- 用户认证和授权
- 结果查询和下载
- 系统状态监控
"""

import asyncio
import logging
import json
import os
import base64
from typing import Dict, List, Optional, Any
from datetime import datetime, timedelta
import uuid

from fastapi import FastAPI, HTTPException, Depends, UploadFile, File, BackgroundTasks
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field
import uvicorn
import aiohttp
import aiofiles
import jwt
from PIL import Image
import io

logger = logging.getLogger(__name__)

# 数据模型
class UserInfo(BaseModel):
    """用户信息"""
    user_id: str
    username: str
    email: str
    role: str = "user"
    created_at: datetime = Field(default_factory=datetime.now)
    last_login: Optional[datetime] = None

class LoginRequest(BaseModel):
    """登录请求"""
    username: str
    password: str

class TaskSubmitRequest(BaseModel):
    """任务提交请求"""
    task_type: str = Field(..., description="任务类型：image_generation, text_generation")
    prompt: str = Field(..., description="任务提示词")
    model_name: str = Field(..., description="使用的AI模型名称")
    parameters: Dict = Field(default_factory=dict, description="模型参数")
    priority: int = Field(default=1, description="任务优先级 1-10")

class TaskResponse(BaseModel):
    """任务响应"""
    task_id: str
    status: str
    created_at: datetime
    estimated_time: Optional[int] = None
    progress: Optional[float] = None
    result_url: Optional[str] = None
    error_message: Optional[str] = None

class SystemStatus(BaseModel):
    """系统状态"""
    total_nodes: int
    online_nodes: int
    total_tasks: int
    running_tasks: int
    completed_tasks: int
    failed_tasks: int
    average_response_time: float
    system_health: str

class ClientAPI:
    """客户端API服务类"""
    
    def __init__(self, control_plane_url: str = "http://localhost:8080"):
        self.control_plane_url = control_plane_url
        self.app = FastAPI(
            title="分布式AI服务客户端API",
            description="用户友好的AI服务接口",
            version="1.0.0"
        )
        
        # 用户管理
        self.users: Dict[str, UserInfo] = {}
        self.user_sessions: Dict[str, str] = {}  # token -> user_id
        
        # JWT配置
        self.jwt_secret = "your-secret-key"  # 实际应该从环境变量获取
        self.jwt_algorithm = "HS256"
        self.jwt_expire_hours = 24
        
        # 文件存储配置
        self.upload_dir = "/tmp/uploads"
        self.result_dir = "/tmp/results"
        os.makedirs(self.upload_dir, exist_ok=True)
        os.makedirs(self.result_dir, exist_ok=True)
        
        # 配置CORS
        self.app.add_middleware(
            CORSMiddleware,
            allow_origins=["*"],
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )
        
        # 安全认证
        self.security = HTTPBearer()
        
        # 注册路由
        self._register_routes()
        
        # 初始化测试用户
        self._init_test_users()
        
        logger.info("客户端API服务初始化完成")
    
    def _init_test_users(self):
        """初始化测试用户"""
        test_users = [
            UserInfo(
                user_id="user-001",
                username="admin",
                email="admin@distributed-ai.local",
                role="admin"
            ),
            UserInfo(
                user_id="user-002",
                username="demo",
                email="demo@distributed-ai.local",
                role="user"
            )
        ]
        
        for user in test_users:
            self.users[user.username] = user
        
        logger.info(f"初始化了 {len(test_users)} 个测试用户")
    
    def _register_routes(self):
        """注册API路由"""
        
        @self.app.get("/")
        async def root():
            return {
                "service": "分布式AI服务客户端API",
                "version": "1.0.0",
                "status": "running"
            }
        
        @self.app.post("/auth/login")
        async def login(request: LoginRequest):
            """用户登录"""
            try:
                # 简单的用户验证（实际应该使用数据库和密码哈希）
                if request.username not in self.users:
                    raise HTTPException(status_code=401, detail="用户不存在")
                
                user = self.users[request.username]
                
                # 简化的密码验证（实际应该验证哈希密码）
                if request.password != "password":  # 测试密码
                    raise HTTPException(status_code=401, detail="密码错误")
                
                # 生成JWT令牌
                token_data = {
                    "user_id": user.user_id,
                    "username": user.username,
                    "role": user.role,
                    "exp": datetime.utcnow() + timedelta(hours=self.jwt_expire_hours)
                }
                
                token = jwt.encode(token_data, self.jwt_secret, algorithm=self.jwt_algorithm)
                
                # 保存会话
                self.user_sessions[token] = user.user_id
                
                # 更新最后登录时间
                user.last_login = datetime.now()
                
                return {
                    "access_token": token,
                    "token_type": "bearer",
                    "expires_in": self.jwt_expire_hours * 3600,
                    "user_info": {
                        "user_id": user.user_id,
                        "username": user.username,
                        "email": user.email,
                        "role": user.role
                    }
                }
                
            except HTTPException:
                raise
            except Exception as e:
                logger.error(f"登录失败: {str(e)}")
                raise HTTPException(status_code=500, detail="登录失败")
        
        @self.app.post("/auth/logout")
        async def logout(credentials: HTTPAuthorizationCredentials = Depends(self.security)):
            """用户登出"""
            try:
                token = credentials.credentials
                
                if token in self.user_sessions:
                    del self.user_sessions[token]
                
                return {"message": "登出成功"}
                
            except Exception as e:
                logger.error(f"登出失败: {str(e)}")
                raise HTTPException(status_code=500, detail="登出失败")
        
        @self.app.get("/auth/profile")
        async def get_profile(current_user: UserInfo = Depends(self._get_current_user)):
            """获取用户资料"""
            return {
                "user_id": current_user.user_id,
                "username": current_user.username,
                "email": current_user.email,
                "role": current_user.role,
                "created_at": current_user.created_at,
                "last_login": current_user.last_login
            }
        
        @self.app.post("/tasks/submit", response_model=TaskResponse)
        async def submit_task(
            request: TaskSubmitRequest,
            background_tasks: BackgroundTasks,
            current_user: UserInfo = Depends(self._get_current_user)
        ):
            """提交AI任务"""
            try:
                # 构建任务请求
                task_data = {
                    "task_type": request.task_type,
                    "prompt": request.prompt,
                    "model_name": request.model_name,
                    "parameters": request.parameters,
                    "priority": request.priority,
                    "user_id": current_user.user_id
                }
                
                # 发送到控制层
                async with aiohttp.ClientSession() as session:
                    async with session.post(
                        f"{self.control_plane_url}/tasks",
                        json=task_data,
                        headers={"Authorization": f"Bearer {self._generate_service_token()}"},
                        timeout=aiohttp.ClientTimeout(total=30)
                    ) as response:
                        if response.status == 200:
                            result = await response.json()
                            
                            return TaskResponse(
                                task_id=result["task_id"],
                                status=result["status"],
                                created_at=datetime.fromisoformat(result["created_at"]),
                                estimated_time=result.get("estimated_time"),
                                progress=0.0
                            )
                        else:
                            error_text = await response.text()
                            raise HTTPException(status_code=response.status, detail=error_text)
                
            except HTTPException:
                raise
            except Exception as e:
                logger.error(f"提交任务失败: {str(e)}")
                raise HTTPException(status_code=500, detail=f"提交任务失败: {str(e)}")
        
        @self.app.get("/tasks/{task_id}", response_model=TaskResponse)
        async def get_task_status(
            task_id: str,
            current_user: UserInfo = Depends(self._get_current_user)
        ):
            """获取任务状态"""
            try:
                # 从控制层获取任务状态
                async with aiohttp.ClientSession() as session:
                    async with session.get(
                        f"{self.control_plane_url}/tasks/{task_id}",
                        headers={"Authorization": f"Bearer {self._generate_service_token()}"},
                        timeout=aiohttp.ClientTimeout(total=10)
                    ) as response:
                        if response.status == 200:
                            result = await response.json()
                            
                            # 检查用户权限
                            if result.get("user_id") != current_user.user_id and current_user.role != "admin":
                                raise HTTPException(status_code=403, detail="无权访问此任务")
                            
                            return TaskResponse(
                                task_id=task_id,
                                status=result["status"],
                                created_at=datetime.fromisoformat(result["created_at"]),
                                estimated_time=result.get("estimated_time"),
                                progress=result.get("progress", 0.0),
                                result_url=f"/tasks/{task_id}/result" if result.get("result_available") else None,
                                error_message=result.get("error_message")
                            )
                        elif response.status == 404:
                            raise HTTPException(status_code=404, detail="任务不存在")
                        else:
                            error_text = await response.text()
                            raise HTTPException(status_code=response.status, detail=error_text)
                
            except HTTPException:
                raise
            except Exception as e:
                logger.error(f"获取任务状态失败: {str(e)}")
                raise HTTPException(status_code=500, detail=f"获取任务状态失败: {str(e)}")
        
        @self.app.get("/tasks/{task_id}/result")
        async def get_task_result(
            task_id: str,
            current_user: UserInfo = Depends(self._get_current_user)
        ):
            """获取任务结果"""
            try:
                # 首先检查任务状态和权限
                task_status = await self._get_task_status_internal(task_id, current_user)
                
                if task_status["status"] != "completed":
                    raise HTTPException(status_code=400, detail="任务尚未完成")
                
                # 从控制层获取结果数据
                async with aiohttp.ClientSession() as session:
                    async with session.get(
                        f"{self.control_plane_url}/tasks/{task_id}/result",
                        headers={"Authorization": f"Bearer {self._generate_service_token()}"},
                        timeout=aiohttp.ClientTimeout(total=30)
                    ) as response:
                        if response.status == 200:
                            content_type = response.headers.get('content-type', 'application/octet-stream')
                            
                            if content_type.startswith('image/'):
                                # 图片结果
                                image_data = await response.read()
                                return StreamingResponse(
                                    io.BytesIO(image_data),
                                    media_type=content_type,
                                    headers={"Content-Disposition": f"attachment; filename={task_id}.png"}
                                )
                            elif content_type.startswith('text/'):
                                # 文本结果
                                text_data = await response.text()
                                return {"result": text_data, "type": "text"}
                            else:
                                # 其他类型
                                data = await response.read()
                                return StreamingResponse(
                                    io.BytesIO(data),
                                    media_type=content_type,
                                    headers={"Content-Disposition": f"attachment; filename={task_id}"}
                                )
                        else:
                            error_text = await response.text()
                            raise HTTPException(status_code=response.status, detail=error_text)
                
            except HTTPException:
                raise
            except Exception as e:
                logger.error(f"获取任务结果失败: {str(e)}")
                raise HTTPException(status_code=500, detail=f"获取任务结果失败: {str(e)}")
        
        @self.app.delete("/tasks/{task_id}")
        async def cancel_task(
            task_id: str,
            current_user: UserInfo = Depends(self._get_current_user)
        ):
            """取消任务"""
            try:
                # 检查任务权限
                task_status = await self._get_task_status_internal(task_id, current_user)
                
                # 发送取消请求到控制层
                async with aiohttp.ClientSession() as session:
                    async with session.delete(
                        f"{self.control_plane_url}/tasks/{task_id}",
                        headers={"Authorization": f"Bearer {self._generate_service_token()}"},
                        timeout=aiohttp.ClientTimeout(total=10)
                    ) as response:
                        if response.status == 200:
                            result = await response.json()
                            return result
                        else:
                            error_text = await response.text()
                            raise HTTPException(status_code=response.status, detail=error_text)
                
            except HTTPException:
                raise
            except Exception as e:
                logger.error(f"取消任务失败: {str(e)}")
                raise HTTPException(status_code=500, detail=f"取消任务失败: {str(e)}")
        
        @self.app.get("/tasks")
        async def list_user_tasks(
            status: Optional[str] = None,
            limit: int = 20,
            offset: int = 0,
            current_user: UserInfo = Depends(self._get_current_user)
        ):
            """获取用户任务列表"""
            try:
                # 从控制层获取用户任务列表
                params = {
                    "user_id": current_user.user_id,
                    "limit": limit,
                    "offset": offset
                }
                if status:
                    params["status"] = status
                
                async with aiohttp.ClientSession() as session:
                    async with session.get(
                        f"{self.control_plane_url}/tasks",
                        params=params,
                        headers={"Authorization": f"Bearer {self._generate_service_token()}"},
                        timeout=aiohttp.ClientTimeout(total=10)
                    ) as response:
                        if response.status == 200:
                            result = await response.json()
                            return result
                        else:
                            # 如果控制层不可用，返回空列表
                            logger.warning(f"控制层不可用，返回空任务列表: {response.status}")
                            return {
                                "tasks": [],
                                "total": 0,
                                "limit": limit,
                                "offset": offset
                            }
                
            except Exception as e:
                logger.error(f"获取任务列表失败: {str(e)}")
                # 返回空列表而不是抛出异常
                return {
                    "tasks": [],
                    "total": 0,
                    "limit": limit,
                    "offset": offset
                }
        
        @self.app.get("/system/status", response_model=SystemStatus)
        async def get_system_status(current_user: UserInfo = Depends(self._get_current_user)):
            """获取系统状态"""
            try:
                # 从控制层获取系统指标
                async with aiohttp.ClientSession() as session:
                    async with session.get(
                        f"{self.control_plane_url}/metrics",
                        headers={"Authorization": f"Bearer {self._generate_service_token()}"},
                        timeout=aiohttp.ClientTimeout(total=10)
                    ) as response:
                        if response.status == 200:
                            metrics = await response.json()
                            
                            return SystemStatus(
                                total_nodes=metrics.get("cluster", {}).get("total_nodes", 0),
                                online_nodes=metrics.get("cluster", {}).get("online_nodes", 0),
                                total_tasks=metrics.get("tasks", {}).get("total", 0),
                                running_tasks=metrics.get("tasks", {}).get("running", 0),
                                completed_tasks=metrics.get("tasks", {}).get("completed", 0),
                                failed_tasks=metrics.get("tasks", {}).get("failed", 0),
                                average_response_time=metrics.get("performance", {}).get("avg_response_time", 0.0),
                                system_health=metrics.get("health", {}).get("status", "healthy")
                            )
                        else:
                            # 返回默认状态
                            return SystemStatus(
                                total_nodes=0,
                                online_nodes=0,
                                total_tasks=0,
                                running_tasks=0,
                                completed_tasks=0,
                                failed_tasks=0,
                                average_response_time=0.0,
                                system_health="unknown"
                            )
                
            except Exception as e:
                logger.error(f"获取系统状态失败: {str(e)}")
                # 返回默认状态而不是抛出异常
                return SystemStatus(
                    total_nodes=0,
                    online_nodes=0,
                    total_tasks=0,
                    running_tasks=0,
                    completed_tasks=0,
                    failed_tasks=0,
                    average_response_time=0.0,
                    system_health="error"
                )
        
        @self.app.get("/models")
        async def list_available_models(current_user: UserInfo = Depends(self._get_current_user)):
            """获取可用模型列表"""
            try:
                # 返回支持的模型列表
                models = [
                    {
                        "model_id": "stable-diffusion-v1-5",
                        "name": "Stable Diffusion v1.5",
                        "type": "image_generation",
                        "description": "高质量图像生成模型",
                        "parameters": {
                            "width": {"type": "int", "default": 512, "min": 256, "max": 1024},
                            "height": {"type": "int", "default": 512, "min": 256, "max": 1024},
                            "steps": {"type": "int", "default": 20, "min": 10, "max": 50},
                            "guidance_scale": {"type": "float", "default": 7.5, "min": 1.0, "max": 20.0}
                        }
                    },
                    {
                        "model_id": "stable-diffusion-xl",
                        "name": "Stable Diffusion XL",
                        "type": "image_generation",
                        "description": "更高质量的图像生成模型",
                        "parameters": {
                            "width": {"type": "int", "default": 1024, "min": 512, "max": 2048},
                            "height": {"type": "int", "default": 1024, "min": 512, "max": 2048},
                            "steps": {"type": "int", "default": 30, "min": 20, "max": 50},
                            "guidance_scale": {"type": "float", "default": 7.5, "min": 1.0, "max": 20.0}
                        }
                    },
                    {
                        "model_id": "llama-2-7b",
                        "name": "LLaMA 2 7B",
                        "type": "text_generation",
                        "description": "强大的文本生成模型",
                        "parameters": {
                            "max_length": {"type": "int", "default": 512, "min": 50, "max": 2048},
                            "temperature": {"type": "float", "default": 0.7, "min": 0.1, "max": 2.0},
                            "top_p": {"type": "float", "default": 0.9, "min": 0.1, "max": 1.0}
                        }
                    }
                ]
                
                return {"models": models}
                
            except Exception as e:
                logger.error(f"获取模型列表失败: {str(e)}")
                raise HTTPException(status_code=500, detail=f"获取模型列表失败: {str(e)}")
        
        @self.app.post("/upload")
        async def upload_file(
            file: UploadFile = File(...),
            current_user: UserInfo = Depends(self._get_current_user)
        ):
            """上传文件"""
            try:
                # 检查文件类型
                allowed_types = ["image/jpeg", "image/png", "image/webp", "text/plain"]
                if file.content_type not in allowed_types:
                    raise HTTPException(status_code=400, detail="不支持的文件类型")
                
                # 生成文件名
                file_id = str(uuid.uuid4())
                file_extension = file.filename.split('.')[-1] if '.' in file.filename else 'bin'
                filename = f"{file_id}.{file_extension}"
                file_path = os.path.join(self.upload_dir, filename)
                
                # 保存文件
                async with aiofiles.open(file_path, 'wb') as f:
                    content = await file.read()
                    await f.write(content)
                
                return {
                    "file_id": file_id,
                    "filename": filename,
                    "size": len(content),
                    "content_type": file.content_type,
                    "upload_time": datetime.now().isoformat()
                }
                
            except HTTPException:
                raise
            except Exception as e:
                logger.error(f"上传文件失败: {str(e)}")
                raise HTTPException(status_code=500, detail=f"上传文件失败: {str(e)}")
    
    async def _get_current_user(self, credentials: HTTPAuthorizationCredentials = Depends(HTTPBearer())) -> UserInfo:
        """获取当前用户"""
        try:
            token = credentials.credentials
            
            # 验证JWT令牌
            try:
                payload = jwt.decode(token, self.jwt_secret, algorithms=[self.jwt_algorithm])
                username = payload.get("username")
                
                if not username or username not in self.users:
                    raise HTTPException(status_code=401, detail="无效的令牌")
                
                return self.users[username]
                
            except jwt.ExpiredSignatureError:
                raise HTTPException(status_code=401, detail="令牌已过期")
            except jwt.InvalidTokenError:
                raise HTTPException(status_code=401, detail="无效的令牌")
            
        except HTTPException:
            raise
        except Exception as e:
            logger.error(f"获取当前用户失败: {str(e)}")
            raise HTTPException(status_code=401, detail="认证失败")
    
    def _generate_service_token(self) -> str:
        """生成服务间通信令牌"""
        # 生成用于服务间通信的JWT令牌
        try:
            service_payload = {
                "service": "client-api",
                "iat": datetime.utcnow(),
                "exp": datetime.utcnow() + timedelta(hours=1),
                "scope": "internal"
            }
            
            service_token = jwt.encode(service_payload, self.jwt_secret, algorithm=self.jwt_algorithm)
            return service_token
            
        except Exception as e:
            logger.error(f"生成服务令牌失败: {e}")
            # 回退到基本认证
            return "service-internal-auth"
    
    async def _get_task_status_internal(self, task_id: str, current_user: UserInfo) -> Dict:
        """内部获取任务状态"""
        async with aiohttp.ClientSession() as session:
            async with session.get(
                f"{self.control_plane_url}/tasks/{task_id}",
                headers={"Authorization": f"Bearer {self._generate_service_token()}"},
                timeout=aiohttp.ClientTimeout(total=10)
            ) as response:
                if response.status == 200:
                    result = await response.json()
                    
                    # 检查用户权限
                    if result.get("user_id") != current_user.user_id and current_user.role != "admin":
                        raise HTTPException(status_code=403, detail="无权访问此任务")
                    
                    return result
                elif response.status == 404:
                    raise HTTPException(status_code=404, detail="任务不存在")
                else:
                    error_text = await response.text()
                    raise HTTPException(status_code=response.status, detail=error_text)
    
    async def start_server(self, host: str = "0.0.0.0", port: int = 8000):
        """启动API服务器"""
        logger.info(f"启动客户端API服务器: {host}:{port}")
        config = uvicorn.Config(
            app=self.app,
            host=host,
            port=port,
            log_level="info"
        )
        server = uvicorn.Server(config)
        await server.serve()

# 创建全局API实例
client_api = ClientAPI()

if __name__ == "__main__":
    asyncio.run(client_api.start_server())