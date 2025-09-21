"""
容器运行时管理器

负责管理Worker节点上的容器运行时：
- Docker/containerd容器管理
- 镜像拉取和缓存
- 容器生命周期管理
- 资源限制和监控
"""

import asyncio
import logging
import json
import subprocess
import os
import shutil
from typing import Dict, List, Optional, Tuple
from datetime import datetime
import docker
import requests
import tarfile
import tempfile

logger = logging.getLogger(__name__)

class ContainerRuntime:
    """容器运行时管理器类"""
    
    def __init__(self, runtime_type: str = "docker"):
        self.runtime_type = runtime_type
        self.docker_client = None
        self.containerd_client = None
        
        # 配置
        self.image_cache_dir = "/opt/ai-models/images"
        self.max_cache_size = 50 * 1024**3  # 50GB
        self.registry_mirrors = [
            "https://registry.cn-hangzhou.aliyuncs.com",
            "https://docker.mirrors.ustc.edu.cn"
        ]
        
        # 初始化运行时
        self._init_runtime()
        
        logger.info(f"容器运行时管理器初始化完成: {runtime_type}")
    
    def _init_runtime(self):
        """初始化容器运行时"""
        try:
            if self.runtime_type == "docker":
                self.docker_client = docker.from_env()
                logger.info("Docker客户端初始化成功")
            elif self.runtime_type == "containerd":
                # 初始化containerd客户端
                try:
                    import subprocess
                    # 检查containerd是否可用
                    result = subprocess.run(['ctr', 'version'], capture_output=True, text=True)
                    if result.returncode == 0:
                        self.containerd_available = True
                        logger.info("containerd客户端初始化成功")
                    else:
                        raise RuntimeError("containerd不可用")
                except Exception as e:
                    logger.error(f"containerd初始化失败: {e}")
                    # 回退到docker
                    self.runtime_type = "docker"
                    self.docker_client = docker.from_env()
                    logger.info("回退到Docker运行时")
            else:
                raise ValueError(f"不支持的运行时类型: {self.runtime_type}")
                
            # 创建缓存目录
            os.makedirs(self.image_cache_dir, exist_ok=True)
            
        except Exception as e:
            logger.error(f"初始化容器运行时失败: {str(e)}")
            raise
    
    async def pull_image(self, image_name: str, tag: str = "latest") -> bool:
        """
        拉取镜像
        
        Args:
            image_name: 镜像名称
            tag: 镜像标签
            
        Returns:
            拉取是否成功
        """
        try:
            full_image_name = f"{image_name}:{tag}"
            
            # 检查镜像是否已存在
            if await self._image_exists(full_image_name):
                logger.info(f"镜像已存在: {full_image_name}")
                return True
            
            logger.info(f"开始拉取镜像: {full_image_name}")
            
            if self.runtime_type == "docker":
                success = await self._pull_docker_image(full_image_name)
            elif self.runtime_type == "containerd":
                success = await self._pull_containerd_image(full_image_name)
            else:
                return False
            
            if success:
                logger.info(f"镜像拉取成功: {full_image_name}")
                await self._update_image_cache_info(full_image_name)
            else:
                logger.error(f"镜像拉取失败: {full_image_name}")
            
            return success
            
        except Exception as e:
            logger.error(f"拉取镜像失败: {str(e)}")
            return False
    
    async def _pull_docker_image(self, image_name: str) -> bool:
        """使用Docker拉取镜像"""
        try:
            # 尝试从不同的镜像源拉取
            for registry in [""] + self.registry_mirrors:
                try:
                    if registry:
                        # 构建镜像源URL
                        if "/" in image_name:
                            repo_image = image_name.split("/", 1)[1]
                        else:
                            repo_image = f"library/{image_name}"
                        full_name = f"{registry.replace('https://', '')}/{repo_image}"
                    else:
                        full_name = image_name
                    
                    logger.info(f"尝试从 {registry or 'Docker Hub'} 拉取: {full_name}")
                    
                    # 使用Docker客户端拉取
                    image = self.docker_client.images.pull(full_name)
                    
                    # 如果使用了镜像源，重新标记为原始名称
                    if registry and full_name != image_name:
                        image.tag(image_name)
                        # 删除临时标签
                        self.docker_client.images.remove(full_name, force=True)
                    
                    return True
                    
                except Exception as e:
                    logger.warning(f"从 {registry or 'Docker Hub'} 拉取失败: {str(e)}")
                    continue
            
            return False
            
        except Exception as e:
            logger.error(f"Docker拉取镜像失败: {str(e)}")
            return False
    
    async def _pull_containerd_image(self, image_name: str) -> bool:
        """使用containerd拉取镜像"""
        try:
            # 使用ctr命令拉取镜像
            cmd = ["ctr", "image", "pull", image_name]
            
            process = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE
            )
            
            stdout, stderr = await process.communicate()
            
            if process.returncode == 0:
                logger.info(f"containerd拉取镜像成功: {image_name}")
                return True
            else:
                logger.error(f"containerd拉取镜像失败: {stderr.decode()}")
                return False
                
        except Exception as e:
            logger.error(f"containerd拉取镜像失败: {str(e)}")
            return False
    
    async def _image_exists(self, image_name: str) -> bool:
        """检查镜像是否存在"""
        try:
            if self.runtime_type == "docker":
                try:
                    self.docker_client.images.get(image_name)
                    return True
                except docker.errors.ImageNotFound:
                    return False
            elif self.runtime_type == "containerd":
                cmd = ["ctr", "image", "ls", "-q", image_name]
                process = await asyncio.create_subprocess_exec(
                    *cmd,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE
                )
                stdout, _ = await process.communicate()
                return len(stdout.decode().strip()) > 0
            
            return False
            
        except Exception as e:
            logger.error(f"检查镜像存在性失败: {str(e)}")
            return False
    
    async def create_container(self, 
                             container_name: str,
                             image_name: str,
                             command: Optional[List[str]] = None,
                             environment: Optional[Dict[str, str]] = None,
                             volumes: Optional[Dict[str, str]] = None,
                             ports: Optional[Dict[str, int]] = None,
                             resource_limits: Optional[Dict] = None,
                             gpu_access: bool = False) -> Optional[str]:
        """
        创建容器
        
        Args:
            container_name: 容器名称
            image_name: 镜像名称
            command: 启动命令
            environment: 环境变量
            volumes: 卷挂载
            ports: 端口映射
            resource_limits: 资源限制
            gpu_access: 是否需要GPU访问
            
        Returns:
            容器ID，失败返回None
        """
        try:
            logger.info(f"创建容器: {container_name}")
            
            if self.runtime_type == "docker":
                container_id = await self._create_docker_container(
                    container_name, image_name, command, environment,
                    volumes, ports, resource_limits, gpu_access
                )
            elif self.runtime_type == "containerd":
                container_id = await self._create_containerd_container(
                    container_name, image_name, command, environment,
                    volumes, resource_limits
                )
            else:
                return None
            
            if container_id:
                logger.info(f"容器创建成功: {container_name} ({container_id})")
            
            return container_id
            
        except Exception as e:
            logger.error(f"创建容器失败: {str(e)}")
            return None
    
    async def _create_docker_container(self,
                                     container_name: str,
                                     image_name: str,
                                     command: Optional[List[str]],
                                     environment: Optional[Dict[str, str]],
                                     volumes: Optional[Dict[str, str]],
                                     ports: Optional[Dict[str, int]],
                                     resource_limits: Optional[Dict],
                                     gpu_access: bool) -> Optional[str]:
        """使用Docker创建容器"""
        try:
            # 构建容器配置
            container_config = {
                "name": container_name,
                "image": image_name,
                "detach": True,
                "remove": True,  # 容器停止后自动删除
            }
            
            # 添加命令
            if command:
                container_config["command"] = command
            
            # 添加环境变量
            if environment:
                container_config["environment"] = environment
            
            # 添加卷挂载
            if volumes:
                container_config["volumes"] = volumes
            
            # 添加端口映射
            if ports:
                container_config["ports"] = ports
            
            # 添加资源限制
            if resource_limits:
                container_config.update(self._build_docker_resource_limits(resource_limits))
            
            # 添加GPU支持
            if gpu_access:
                container_config["runtime"] = "nvidia"
                container_config["environment"] = container_config.get("environment", {})
                container_config["environment"]["NVIDIA_VISIBLE_DEVICES"] = "all"
            
            # 创建并启动容器
            container = self.docker_client.containers.run(**container_config)
            
            return container.id
            
        except Exception as e:
            logger.error(f"Docker创建容器失败: {str(e)}")
            return None
    
    def _build_docker_resource_limits(self, resource_limits: Dict) -> Dict:
        """构建Docker资源限制配置"""
        config = {}
        
        if "cpu_limit" in resource_limits:
            config["cpu_quota"] = int(resource_limits["cpu_limit"] * 100000)
            config["cpu_period"] = 100000
        
        if "memory_limit" in resource_limits:
            config["mem_limit"] = resource_limits["memory_limit"]
        
        if "cpu_shares" in resource_limits:
            config["cpu_shares"] = resource_limits["cpu_shares"]
        
        return config
    
    async def _create_containerd_container(self,
                                         container_name: str,
                                         image_name: str,
                                         command: Optional[List[str]],
                                         environment: Optional[Dict[str, str]],
                                         volumes: Optional[Dict[str, str]],
                                         resource_limits: Optional[Dict]) -> Optional[str]:
        """使用containerd创建容器"""
        try:
            # 构建ctr命令
            cmd = ["ctr", "run", "--rm", "-d"]
            
            # 添加环境变量
            if environment:
                for key, value in environment.items():
                    cmd.extend(["--env", f"{key}={value}"])
            
            # 添加卷挂载
            if volumes:
                for host_path, container_path in volumes.items():
                    cmd.extend(["--mount", f"type=bind,src={host_path},dst={container_path}"])
            
            # 添加资源限制
            if resource_limits:
                if "memory_limit" in resource_limits:
                    cmd.extend(["--memory-limit", str(resource_limits["memory_limit"])])
                if "cpu_limit" in resource_limits:
                    cmd.extend(["--cpus", str(resource_limits["cpu_limit"])])
            
            # 添加镜像和容器名
            cmd.extend([image_name, container_name])
            
            # 添加启动命令
            if command:
                cmd.extend(command)
            
            # 执行命令
            process = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE
            )
            
            stdout, stderr = await process.communicate()
            
            if process.returncode == 0:
                return container_name  # containerd使用容器名作为ID
            else:
                logger.error(f"containerd创建容器失败: {stderr.decode()}")
                return None
                
        except Exception as e:
            logger.error(f"containerd创建容器失败: {str(e)}")
            return None
    
    async def start_container(self, container_id: str) -> bool:
        """启动容器"""
        try:
            if self.runtime_type == "docker":
                container = self.docker_client.containers.get(container_id)
                container.start()
                return True
            elif self.runtime_type == "containerd":
                cmd = ["ctr", "task", "start", container_id]
                process = await asyncio.create_subprocess_exec(*cmd)
                await process.communicate()
                return process.returncode == 0
            
            return False
            
        except Exception as e:
            logger.error(f"启动容器失败: {str(e)}")
            return False
    
    async def stop_container(self, container_id: str, timeout: int = 30) -> bool:
        """停止容器"""
        try:
            if self.runtime_type == "docker":
                container = self.docker_client.containers.get(container_id)
                container.stop(timeout=timeout)
                return True
            elif self.runtime_type == "containerd":
                cmd = ["ctr", "task", "kill", container_id, "SIGTERM"]
                process = await asyncio.create_subprocess_exec(*cmd)
                await process.communicate()
                
                # 等待容器停止
                await asyncio.sleep(timeout)
                
                # 强制杀死
                cmd = ["ctr", "task", "kill", container_id, "SIGKILL"]
                process = await asyncio.create_subprocess_exec(*cmd)
                await process.communicate()
                
                return True
            
            return False
            
        except Exception as e:
            logger.error(f"停止容器失败: {str(e)}")
            return False
    
    async def remove_container(self, container_id: str, force: bool = False) -> bool:
        """删除容器"""
        try:
            if self.runtime_type == "docker":
                container = self.docker_client.containers.get(container_id)
                container.remove(force=force)
                return True
            elif self.runtime_type == "containerd":
                # 先删除任务
                cmd = ["ctr", "task", "delete", container_id]
                process = await asyncio.create_subprocess_exec(*cmd)
                await process.communicate()
                
                # 再删除容器
                cmd = ["ctr", "container", "delete", container_id]
                process = await asyncio.create_subprocess_exec(*cmd)
                await process.communicate()
                
                return True
            
            return False
            
        except Exception as e:
            logger.error(f"删除容器失败: {str(e)}")
            return False
    
    async def get_container_status(self, container_id: str) -> Optional[Dict]:
        """获取容器状态"""
        try:
            if self.runtime_type == "docker":
                container = self.docker_client.containers.get(container_id)
                return {
                    "id": container.id,
                    "name": container.name,
                    "status": container.status,
                    "image": container.image.tags[0] if container.image.tags else "unknown",
                    "created": container.attrs["Created"],
                    "started": container.attrs["State"]["StartedAt"],
                    "finished": container.attrs["State"]["FinishedAt"],
                    "exit_code": container.attrs["State"]["ExitCode"],
                    "ports": container.ports,
                    "mounts": [mount["Source"] + ":" + mount["Destination"] 
                              for mount in container.attrs["Mounts"]]
                }
            elif self.runtime_type == "containerd":
                # 获取容器信息
                cmd = ["ctr", "container", "info", container_id]
                process = await asyncio.create_subprocess_exec(
                    *cmd,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE
                )
                stdout, stderr = await process.communicate()
                
                if process.returncode == 0:
                    info = json.loads(stdout.decode())
                    return {
                        "id": container_id,
                        "name": container_id,
                        "status": "running",  # 简化状态
                        "image": info.get("Image", "unknown"),
                        "created": info.get("CreatedAt", ""),
                        "labels": info.get("Labels", {})
                    }
            
            return None
            
        except Exception as e:
            logger.error(f"获取容器状态失败: {str(e)}")
            return None
    
    async def get_container_logs(self, container_id: str, tail: int = 100) -> str:
        """获取容器日志"""
        try:
            if self.runtime_type == "docker":
                container = self.docker_client.containers.get(container_id)
                logs = container.logs(tail=tail, timestamps=True)
                return logs.decode('utf-8', errors='ignore')
            elif self.runtime_type == "containerd":
                # containerd日志需要通过其他方式获取
                return "containerd日志获取暂未实现"
            
            return ""
            
        except Exception as e:
            logger.error(f"获取容器日志失败: {str(e)}")
            return ""
    
    async def execute_in_container(self, 
                                 container_id: str, 
                                 command: List[str],
                                 workdir: Optional[str] = None) -> Tuple[int, str, str]:
        """在容器中执行命令"""
        try:
            if self.runtime_type == "docker":
                container = self.docker_client.containers.get(container_id)
                
                exec_config = {
                    "cmd": command,
                    "stdout": True,
                    "stderr": True
                }
                
                if workdir:
                    exec_config["workdir"] = workdir
                
                exec_result = container.exec_run(**exec_config)
                
                return (
                    exec_result.exit_code,
                    exec_result.output.decode('utf-8', errors='ignore'),
                    ""  # Docker exec_run将stderr合并到output中
                )
            elif self.runtime_type == "containerd":
                cmd = ["ctr", "task", "exec", "--exec-id", f"exec-{int(time.time())}", 
                       container_id] + command
                
                process = await asyncio.create_subprocess_exec(
                    *cmd,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                    cwd=workdir
                )
                
                stdout, stderr = await process.communicate()
                
                return (
                    process.returncode,
                    stdout.decode('utf-8', errors='ignore'),
                    stderr.decode('utf-8', errors='ignore')
                )
            
            return (1, "", "不支持的运行时类型")
            
        except Exception as e:
            logger.error(f"在容器中执行命令失败: {str(e)}")
            return (1, "", str(e))
    
    async def list_containers(self, all_containers: bool = False) -> List[Dict]:
        """列出容器"""
        try:
            containers = []
            
            if self.runtime_type == "docker":
                docker_containers = self.docker_client.containers.list(all=all_containers)
                for container in docker_containers:
                    containers.append({
                        "id": container.id,
                        "name": container.name,
                        "status": container.status,
                        "image": container.image.tags[0] if container.image.tags else "unknown",
                        "created": container.attrs["Created"],
                        "ports": container.ports
                    })
            elif self.runtime_type == "containerd":
                cmd = ["ctr", "container", "ls", "-q"]
                process = await asyncio.create_subprocess_exec(
                    *cmd,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE
                )
                stdout, _ = await process.communicate()
                
                if process.returncode == 0:
                    container_ids = stdout.decode().strip().split('\n')
                    for container_id in container_ids:
                        if container_id:
                            status = await self.get_container_status(container_id)
                            if status:
                                containers.append(status)
            
            return containers
            
        except Exception as e:
            logger.error(f"列出容器失败: {str(e)}")
            return []
    
    async def list_images(self) -> List[Dict]:
        """列出镜像"""
        try:
            images = []
            
            if self.runtime_type == "docker":
                docker_images = self.docker_client.images.list()
                for image in docker_images:
                    images.append({
                        "id": image.id,
                        "tags": image.tags,
                        "size": image.attrs["Size"],
                        "created": image.attrs["Created"]
                    })
            elif self.runtime_type == "containerd":
                cmd = ["ctr", "image", "ls"]
                process = await asyncio.create_subprocess_exec(
                    *cmd,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE
                )
                stdout, _ = await process.communicate()
                
                if process.returncode == 0:
                    lines = stdout.decode().strip().split('\n')[1:]  # 跳过标题行
                    for line in lines:
                        if line:
                            parts = line.split()
                            if len(parts) >= 3:
                                images.append({
                                    "name": parts[0],
                                    "size": parts[2],
                                    "created": "unknown"
                                })
            
            return images
            
        except Exception as e:
            logger.error(f"列出镜像失败: {str(e)}")
            return []
    
    async def remove_image(self, image_name: str, force: bool = False) -> bool:
        """删除镜像"""
        try:
            if self.runtime_type == "docker":
                self.docker_client.images.remove(image_name, force=force)
                return True
            elif self.runtime_type == "containerd":
                cmd = ["ctr", "image", "remove", image_name]
                process = await asyncio.create_subprocess_exec(*cmd)
                await process.communicate()
                return process.returncode == 0
            
            return False
            
        except Exception as e:
            logger.error(f"删除镜像失败: {str(e)}")
            return False
    
    async def _update_image_cache_info(self, image_name: str):
        """更新镜像缓存信息"""
        try:
            cache_info_file = os.path.join(self.image_cache_dir, "cache_info.json")
            
            # 读取现有缓存信息
            cache_info = {}
            if os.path.exists(cache_info_file):
                with open(cache_info_file, 'r') as f:
                    cache_info = json.load(f)
            
            # 更新镜像信息
            cache_info[image_name] = {
                "pulled_at": datetime.now().isoformat(),
                "last_used": datetime.now().isoformat(),
                "use_count": cache_info.get(image_name, {}).get("use_count", 0) + 1
            }
            
            # 保存缓存信息
            with open(cache_info_file, 'w') as f:
                json.dump(cache_info, f, indent=2)
            
        except Exception as e:
            logger.error(f"更新镜像缓存信息失败: {str(e)}")
    
    async def cleanup_unused_images(self, days: int = 7) -> int:
        """清理未使用的镜像"""
        try:
            cleaned_count = 0
            cutoff_date = datetime.now() - timedelta(days=days)
            
            cache_info_file = os.path.join(self.image_cache_dir, "cache_info.json")
            if not os.path.exists(cache_info_file):
                return 0
            
            with open(cache_info_file, 'r') as f:
                cache_info = json.load(f)
            
            images_to_remove = []
            for image_name, info in cache_info.items():
                last_used = datetime.fromisoformat(info.get("last_used", "1970-01-01"))
                if last_used < cutoff_date:
                    images_to_remove.append(image_name)
            
            # 删除未使用的镜像
            for image_name in images_to_remove:
                if await self.remove_image(image_name):
                    del cache_info[image_name]
                    cleaned_count += 1
                    logger.info(f"清理未使用镜像: {image_name}")
            
            # 更新缓存信息
            with open(cache_info_file, 'w') as f:
                json.dump(cache_info, f, indent=2)
            
            logger.info(f"清理完成，删除了 {cleaned_count} 个未使用镜像")
            return cleaned_count
            
        except Exception as e:
            logger.error(f"清理未使用镜像失败: {str(e)}")
            return 0
    
    async def get_runtime_info(self) -> Dict:
        """获取运行时信息"""
        try:
            info = {
                "runtime_type": self.runtime_type,
                "version": "unknown",
                "containers": len(await self.list_containers(all=True)),
                "images": len(await self.list_images()),
                "cache_dir": self.image_cache_dir
            }
            
            if self.runtime_type == "docker":
                docker_info = self.docker_client.info()
                info.update({
                    "version": self.docker_client.version()["Version"],
                    "total_memory": docker_info.get("MemTotal", 0),
                    "cpu_count": docker_info.get("NCPU", 0),
                    "storage_driver": docker_info.get("Driver", "unknown"),
                    "kernel_version": docker_info.get("KernelVersion", "unknown")
                })
            elif self.runtime_type == "containerd":
                cmd = ["ctr", "version"]
                process = await asyncio.create_subprocess_exec(
                    *cmd,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE
                )
                stdout, _ = await process.communicate()
                
                if process.returncode == 0:
                    version_info = stdout.decode()
                    # 解析版本信息
                    for line in version_info.split('\n'):
                        if 'Version:' in line:
                            info["version"] = line.split(':')[1].strip()
                            break
            
            return info
            
        except Exception as e:
            logger.error(f"获取运行时信息失败: {str(e)}")
            return {"runtime_type": self.runtime_type, "error": str(e)}

if __name__ == "__main__":
    # 测试容器运行时管理器
    async def test_container_runtime():
        runtime = ContainerRuntime("docker")
        
        # 测试拉取镜像
        success = await runtime.pull_image("hello-world", "latest")
        print(f"拉取镜像: {success}")
        
        if success:
            # 测试创建容器
            container_id = await runtime.create_container(
                "test-container",
                "hello-world:latest"
            )
            print(f"创建容器: {container_id}")
            
            if container_id:
                # 获取容器状态
                await asyncio.sleep(2)
                status = await runtime.get_container_status(container_id)
                print(f"容器状态: {status}")
                
                # 获取日志
                logs = await runtime.get_container_logs(container_id)
                print(f"容器日志: {logs}")
        
        # 获取运行时信息
        info = await runtime.get_runtime_info()
        print(f"运行时信息: {info}")
    
    asyncio.run(test_container_runtime())