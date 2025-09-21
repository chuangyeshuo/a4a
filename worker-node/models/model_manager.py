
"""
模型管理器

负责AI模型的管理：
- 模型下载和缓存
- 模型加载和卸载
- 模型版本管理
- P2P模型分发
"""

import asyncio
import logging
import json
import os
import hashlib
import shutil
import tempfile
import aiofiles
import aiohttp
from typing import Dict, List, Optional, Tuple
from datetime import datetime, timedelta
from pathlib import Path
import torch
import transformers
from huggingface_hub import snapshot_download, hf_hub_download
import requests

logger = logging.getLogger(__name__)

class ModelManager:
    """模型管理器类"""
    
    def __init__(self, cache_dir: str = "/opt/models"):
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        
        # 配置
        self.max_cache_size = 50 * 1024**3  # 50GB
        self.chunk_size = 256 * 1024**2     # 256MB分片大小
        self.download_timeout = 3600        # 1小时下载超时
        
        # 模型注册表
        self.model_registry = {
            "stable-diffusion-v1-5": {
                "type": "diffusion",
                "source": "runwayml/stable-diffusion-v1-5",
                "size": 4.27 * 1024**3,  # 4.27GB
                "requirements": {
                    "gpu_memory": 6 * 1024**3,  # 6GB
                    "frameworks": ["torch", "diffusers"]
                }
            },
            "stable-diffusion-xl": {
                "type": "diffusion", 
                "source": "stabilityai/stable-diffusion-xl-base-1.0",
                "size": 6.94 * 1024**3,  # 6.94GB
                "requirements": {
                    "gpu_memory": 8 * 1024**3,  # 8GB
                    "frameworks": ["torch", "diffusers"]
                }
            },
            "llama-2-7b": {
                "type": "language",
                "source": "meta-llama/Llama-2-7b-chat-hf",
                "size": 13.5 * 1024**3,  # 13.5GB
                "requirements": {
                    "gpu_memory": 16 * 1024**3,  # 16GB
                    "frameworks": ["torch", "transformers"]
                }
            },
            "llama-2-13b": {
                "type": "language",
                "source": "meta-llama/Llama-2-13b-chat-hf", 
                "size": 26.0 * 1024**3,  # 26GB
                "requirements": {
                    "gpu_memory": 32 * 1024**3,  # 32GB
                    "frameworks": ["torch", "transformers"]
                }
            }
        }
        
        # 已加载的模型
        self.loaded_models = {}
        
        # P2P节点列表
        self.peer_nodes = []
        
        logger.info(f"模型管理器初始化完成，缓存目录: {self.cache_dir}")
    
    async def download_model(self, model_name: str, force_download: bool = False) -> bool:
        """
        下载模型
        
        Args:
            model_name: 模型名称
            force_download: 是否强制重新下载
            
        Returns:
            下载是否成功
        """
        try:
            if model_name not in self.model_registry:
                logger.error(f"未知模型: {model_name}")
                return False
            
            model_info = self.model_registry[model_name]
            model_path = self.cache_dir / model_name
            
            # 检查模型是否已存在
            if model_path.exists() and not force_download:
                if await self._verify_model_integrity(model_name):
                    logger.info(f"模型已存在且完整: {model_name}")
                    await self._update_model_access_time(model_name)
                    return True
                else:
                    logger.warning(f"模型文件损坏，重新下载: {model_name}")
                    shutil.rmtree(model_path, ignore_errors=True)
            
            logger.info(f"开始下载模型: {model_name}")
            
            # 检查磁盘空间
            if not await self._check_disk_space(model_info["size"]):
                logger.error("磁盘空间不足")
                return False
            
            # 尝试从P2P网络下载
            if await self._download_from_peers(model_name):
                logger.info(f"从P2P网络下载模型成功: {model_name}")
                return True
            
            # 从官方源下载
            success = await self._download_from_official_source(model_name, model_info)
            
            if success:
                await self._save_model_metadata(model_name, model_info)
                await self._update_model_access_time(model_name)
                logger.info(f"模型下载成功: {model_name}")
            else:
                logger.error(f"模型下载失败: {model_name}")
            
            return success
            
        except Exception as e:
            logger.error(f"下载模型失败: {str(e)}")
            return False
    
    async def _download_from_official_source(self, model_name: str, model_info: Dict) -> bool:
        """从官方源下载模型"""
        try:
            source = model_info["source"]
            model_path = self.cache_dir / model_name
            
            # 使用Hugging Face Hub下载
            if "huggingface.co" in source or "/" in source:
                try:
                    # 下载整个模型仓库
                    snapshot_download(
                        repo_id=source,
                        local_dir=str(model_path),
                        local_dir_use_symlinks=False,
                        resume_download=True
                    )
                    return True
                except Exception as e:
                    logger.error(f"Hugging Face下载失败: {str(e)}")
            
            # 尝试直接HTTP下载
            if source.startswith("http"):
                return await self._download_via_http(source, model_path)
            
            return False
            
        except Exception as e:
            logger.error(f"从官方源下载失败: {str(e)}")
            return False
    
    async def _download_via_http(self, url: str, model_path: Path) -> bool:
        """通过HTTP下载模型"""
        try:
            model_path.mkdir(parents=True, exist_ok=True)
            
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=self.download_timeout)) as session:
                async with session.get(url) as response:
                    if response.status == 200:
                        file_path = model_path / "model.bin"
                        
                        async with aiofiles.open(file_path, 'wb') as f:
                            async for chunk in response.content.iter_chunked(8192):
                                await f.write(chunk)
                        
                        return True
                    else:
                        logger.error(f"HTTP下载失败，状态码: {response.status}")
                        return False
            
        except Exception as e:
            logger.error(f"HTTP下载失败: {str(e)}")
            return False
    
    async def _download_from_peers(self, model_name: str) -> bool:
        """从P2P网络下载模型"""
        try:
            if not self.peer_nodes:
                return False
            
            # 查询哪些节点有该模型
            available_peers = await self._query_model_availability(model_name)
            if not available_peers:
                return False
            
            logger.info(f"找到 {len(available_peers)} 个节点有模型 {model_name}")
            
            # 获取模型分片信息
            chunks_info = await self._get_model_chunks_info(model_name, available_peers[0])
            if not chunks_info:
                return False
            
            # 并行下载分片
            model_path = self.cache_dir / model_name
            model_path.mkdir(parents=True, exist_ok=True)
            
            download_tasks = []
            for chunk_info in chunks_info:
                task = asyncio.create_task(
                    self._download_chunk_from_peer(
                        model_name, chunk_info, available_peers, model_path
                    )
                )
                download_tasks.append(task)
            
            # 等待所有分片下载完成
            results = await asyncio.gather(*download_tasks, return_exceptions=True)
            
            # 检查下载结果
            success_count = sum(1 for result in results if result is True)
            if success_count == len(chunks_info):
                # 合并分片
                return await self._merge_model_chunks(model_name, chunks_info, model_path)
            else:
                logger.error(f"分片下载失败，成功: {success_count}/{len(chunks_info)}")
                return False
            
        except Exception as e:
            logger.error(f"从P2P网络下载失败: {str(e)}")
            return False
    
    async def _query_model_availability(self, model_name: str) -> List[str]:
        """查询模型可用性"""
        try:
            available_peers = []
            
            for peer in self.peer_nodes:
                try:
                    async with aiohttp.ClientSession() as session:
                        async with session.get(
                            f"http://{peer}/api/models/{model_name}/availability",
                            timeout=aiohttp.ClientTimeout(total=5)
                        ) as response:
                            if response.status == 200:
                                data = await response.json()
                                if data.get("available"):
                                    available_peers.append(peer)
                except Exception:
                    continue
            
            return available_peers
            
        except Exception as e:
            logger.error(f"查询模型可用性失败: {str(e)}")
            return []
    
    async def _get_model_chunks_info(self, model_name: str, peer: str) -> Optional[List[Dict]]:
        """获取模型分片信息"""
        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(
                    f"http://{peer}/api/models/{model_name}/chunks",
                    timeout=aiohttp.ClientTimeout(total=10)
                ) as response:
                    if response.status == 200:
                        return await response.json()
            
            return None
            
        except Exception as e:
            logger.error(f"获取模型分片信息失败: {str(e)}")
            return None
    
    async def _download_chunk_from_peer(self, 
                                      model_name: str, 
                                      chunk_info: Dict, 
                                      peers: List[str], 
                                      model_path: Path) -> bool:
        """从节点下载分片"""
        try:
            chunk_id = chunk_info["chunk_id"]
            chunk_hash = chunk_info["hash"]
            chunk_size = chunk_info["size"]
            
            # 尝试从多个节点下载
            for peer in peers:
                try:
                    async with aiohttp.ClientSession() as session:
                        async with session.get(
                            f"http://{peer}/api/models/{model_name}/chunks/{chunk_id}",
                            timeout=aiohttp.ClientTimeout(total=300)
                        ) as response:
                            if response.status == 200:
                                chunk_path = model_path / f"chunk_{chunk_id}"
                                
                                # 下载分片
                                async with aiofiles.open(chunk_path, 'wb') as f:
                                    async for chunk in response.content.iter_chunked(8192):
                                        await f.write(chunk)
                                
                                # 验证分片完整性
                                if await self._verify_chunk_hash(chunk_path, chunk_hash):
                                    logger.debug(f"分片下载成功: {chunk_id}")
                                    return True
                                else:
                                    logger.warning(f"分片校验失败: {chunk_id}")
                                    chunk_path.unlink(missing_ok=True)
                
                except Exception as e:
                    logger.warning(f"从节点 {peer} 下载分片 {chunk_id} 失败: {str(e)}")
                    continue
            
            logger.error(f"分片下载失败: {chunk_id}")
            return False
            
        except Exception as e:
            logger.error(f"下载分片失败: {str(e)}")
            return False
    
    async def _verify_chunk_hash(self, chunk_path: Path, expected_hash: str) -> bool:
        """验证分片哈希"""
        try:
            sha256_hash = hashlib.sha256()
            async with aiofiles.open(chunk_path, 'rb') as f:
                async for chunk in aiofiles.iter_chunked(f, 8192):
                    sha256_hash.update(chunk)
            
            return sha256_hash.hexdigest() == expected_hash
            
        except Exception as e:
            logger.error(f"验证分片哈希失败: {str(e)}")
            return False
    
    async def _merge_model_chunks(self, model_name: str, chunks_info: List[Dict], model_path: Path) -> bool:
        """合并模型分片"""
        try:
            # 按分片顺序排序
            chunks_info.sort(key=lambda x: x["chunk_id"])
            
            # 合并分片
            merged_files = {}
            for chunk_info in chunks_info:
                chunk_id = chunk_info["chunk_id"]
                file_name = chunk_info.get("file_name", "model.bin")
                chunk_path = model_path / f"chunk_{chunk_id}"
                
                if file_name not in merged_files:
                    merged_files[file_name] = []
                merged_files[file_name].append(chunk_path)
            
            # 合并每个文件
            for file_name, chunk_paths in merged_files.items():
                output_path = model_path / file_name
                
                async with aiofiles.open(output_path, 'wb') as output_file:
                    for chunk_path in chunk_paths:
                        async with aiofiles.open(chunk_path, 'rb') as chunk_file:
                            async for chunk in aiofiles.iter_chunked(chunk_file, 8192):
                                await output_file.write(chunk)
                
                # 删除分片文件
                for chunk_path in chunk_paths:
                    chunk_path.unlink(missing_ok=True)
            
            logger.info(f"模型分片合并完成: {model_name}")
            return True
            
        except Exception as e:
            logger.error(f"合并模型分片失败: {str(e)}")
            return False
    
    async def load_model(self, model_name: str, device: str = "auto") -> bool:
        """
        加载模型到内存
        
        Args:
            model_name: 模型名称
            device: 设备类型 (cpu, cuda, auto)
            
        Returns:
            加载是否成功
        """
        try:
            if model_name in self.loaded_models:
                logger.info(f"模型已加载: {model_name}")
                return True
            
            if model_name not in self.model_registry:
                logger.error(f"未知模型: {model_name}")
                return False
            
            model_path = self.cache_dir / model_name
            if not model_path.exists():
                logger.error(f"模型文件不存在: {model_name}")
                return False
            
            model_info = self.model_registry[model_name]
            model_type = model_info["type"]
            
            # 确定设备
            if device == "auto":
                device = "cuda" if torch.cuda.is_available() else "cpu"
            
            logger.info(f"开始加载模型: {model_name} 到 {device}")
            
            # 根据模型类型加载
            if model_type == "diffusion":
                model = await self._load_diffusion_model(model_name, model_path, device)
            elif model_type == "language":
                model = await self._load_language_model(model_name, model_path, device)
            else:
                logger.error(f"不支持的模型类型: {model_type}")
                return False
            
            if model:
                self.loaded_models[model_name] = {
                    "model": model,
                    "device": device,
                    "loaded_at": datetime.now(),
                    "last_used": datetime.now(),
                    "use_count": 0
                }
                
                await self._update_model_access_time(model_name)
                logger.info(f"模型加载成功: {model_name}")
                return True
            else:
                logger.error(f"模型加载失败: {model_name}")
                return False
            
        except Exception as e:
            logger.error(f"加载模型失败: {str(e)}")
            return False
    
    async def _load_diffusion_model(self, model_name: str, model_path: Path, device: str):
        """加载扩散模型"""
        try:
            from diffusers import StableDiffusionPipeline
            
            pipeline = StableDiffusionPipeline.from_pretrained(
                str(model_path),
                torch_dtype=torch.float16 if device == "cuda" else torch.float32,
                safety_checker=None,
                requires_safety_checker=False
            )
            
            pipeline = pipeline.to(device)
            
            # 启用内存优化
            if device == "cuda":
                pipeline.enable_attention_slicing()
                pipeline.enable_model_cpu_offload()
            
            return pipeline
            
        except Exception as e:
            logger.error(f"加载扩散模型失败: {str(e)}")
            return None
    
    async def _load_language_model(self, model_name: str, model_path: Path, device: str):
        """加载语言模型"""
        try:
            from transformers import AutoTokenizer, AutoModelForCausalLM
            
            tokenizer = AutoTokenizer.from_pretrained(str(model_path))
            model = AutoModelForCausalLM.from_pretrained(
                str(model_path),
                torch_dtype=torch.float16 if device == "cuda" else torch.float32,
                device_map="auto" if device == "cuda" else None
            )
            
            return {
                "tokenizer": tokenizer,
                "model": model
            }
            
        except Exception as e:
            logger.error(f"加载语言模型失败: {str(e)}")
            return None
    
    async def unload_model(self, model_name: str) -> bool:
        """卸载模型"""
        try:
            if model_name not in self.loaded_models:
                logger.warning(f"模型未加载: {model_name}")
                return True
            
            # 清理GPU内存
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
            
            # 删除模型引用
            del self.loaded_models[model_name]
            
            logger.info(f"模型卸载成功: {model_name}")
            return True
            
        except Exception as e:
            logger.error(f"卸载模型失败: {str(e)}")
            return False
    
    async def get_model(self, model_name: str):
        """获取已加载的模型"""
        if model_name in self.loaded_models:
            model_info = self.loaded_models[model_name]
            model_info["last_used"] = datetime.now()
            model_info["use_count"] += 1
            return model_info["model"]
        return None
    
    async def list_cached_models(self) -> List[Dict]:
        """列出缓存的模型"""
        try:
            cached_models = []
            
            for model_dir in self.cache_dir.iterdir():
                if model_dir.is_dir() and model_dir.name in self.model_registry:
                    model_name = model_dir.name
                    
                    # 获取模型大小
                    size = sum(f.stat().st_size for f in model_dir.rglob('*') if f.is_file())
                    
                    # 获取元数据
                    metadata = await self._load_model_metadata(model_name)
                    
                    cached_models.append({
                        "name": model_name,
                        "path": str(model_dir),
                        "size": size,
                        "size_gb": round(size / (1024**3), 2),
                        "loaded": model_name in self.loaded_models,
                        "metadata": metadata
                    })
            
            return cached_models
            
        except Exception as e:
            logger.error(f"列出缓存模型失败: {str(e)}")
            return []
    
    async def remove_model(self, model_name: str) -> bool:
        """删除模型"""
        try:
            # 先卸载模型
            await self.unload_model(model_name)
            
            # 删除模型文件
            model_path = self.cache_dir / model_name
            if model_path.exists():
                shutil.rmtree(model_path)
                logger.info(f"模型删除成功: {model_name}")
                return True
            else:
                logger.warning(f"模型文件不存在: {model_name}")
                return True
            
        except Exception as e:
            logger.error(f"删除模型失败: {str(e)}")
            return False
    
    async def _verify_model_integrity(self, model_name: str) -> bool:
        """验证模型完整性"""
        try:
            model_path = self.cache_dir / model_name
            metadata = await self._load_model_metadata(model_name)
            
            if not metadata:
                return False
            
            # 检查关键文件是否存在
            required_files = metadata.get("required_files", [])
            for file_name in required_files:
                file_path = model_path / file_name
                if not file_path.exists():
                    logger.warning(f"缺少文件: {file_path}")
                    return False
            
            # 验证文件哈希（如果有）
            file_hashes = metadata.get("file_hashes", {})
            for file_name, expected_hash in file_hashes.items():
                file_path = model_path / file_name
                if file_path.exists():
                    actual_hash = await self._calculate_file_hash(file_path)
                    if actual_hash != expected_hash:
                        logger.warning(f"文件哈希不匹配: {file_path}")
                        return False
            
            return True
            
        except Exception as e:
            logger.error(f"验证模型完整性失败: {str(e)}")
            return False
    
    async def _calculate_file_hash(self, file_path: Path) -> str:
        """计算文件哈希"""
        try:
            sha256_hash = hashlib.sha256()
            async with aiofiles.open(file_path, 'rb') as f:
                async for chunk in aiofiles.iter_chunked(f, 8192):
                    sha256_hash.update(chunk)
            return sha256_hash.hexdigest()
        except Exception as e:
            logger.error(f"计算文件哈希失败: {str(e)}")
            return ""
    
    async def _save_model_metadata(self, model_name: str, model_info: Dict):
        """保存模型元数据"""
        try:
            model_path = self.cache_dir / model_name
            metadata_path = model_path / "metadata.json"
            
            metadata = {
                "name": model_name,
                "source": model_info["source"],
                "type": model_info["type"],
                "size": model_info["size"],
                "requirements": model_info["requirements"],
                "downloaded_at": datetime.now().isoformat(),
                "version": "1.0"
            }
            
            async with aiofiles.open(metadata_path, 'w') as f:
                await f.write(json.dumps(metadata, indent=2))
            
        except Exception as e:
            logger.error(f"保存模型元数据失败: {str(e)}")
    
    async def _load_model_metadata(self, model_name: str) -> Optional[Dict]:
        """加载模型元数据"""
        try:
            model_path = self.cache_dir / model_name
            metadata_path = model_path / "metadata.json"
            
            if metadata_path.exists():
                async with aiofiles.open(metadata_path, 'r') as f:
                    content = await f.read()
                    return json.loads(content)
            
            return None
            
        except Exception as e:
            logger.error(f"加载模型元数据失败: {str(e)}")
            return None
    
    async def _update_model_access_time(self, model_name: str):
        """更新模型访问时间"""
        try:
            access_log_path = self.cache_dir / "access_log.json"
            
            # 读取访问日志
            access_log = {}
            if access_log_path.exists():
                async with aiofiles.open(access_log_path, 'r') as f:
                    content = await f.read()
                    access_log = json.loads(content)
            
            # 更新访问记录
            if model_name not in access_log:
                access_log[model_name] = {"access_count": 0}
            
            access_log[model_name]["last_access"] = datetime.now().isoformat()
            access_log[model_name]["access_count"] += 1
            
            # 保存访问日志
            async with aiofiles.open(access_log_path, 'w') as f:
                await f.write(json.dumps(access_log, indent=2))
            
        except Exception as e:
            logger.error(f"更新模型访问时间失败: {str(e)}")
    
    async def _check_disk_space(self, required_size: int) -> bool:
        """检查磁盘空间"""
        try:
            # 获取可用空间
            stat = shutil.disk_usage(self.cache_dir)
            available_space = stat.free
            
            # 检查是否有足够空间
            if available_space < required_size:
                # 尝试清理缓存
                cleaned_space = await self.cleanup_old_models()
                available_space += cleaned_space
            
            return available_space >= required_size
            
        except Exception as e:
            logger.error(f"检查磁盘空间失败: {str(e)}")
            return False
    
    async def cleanup_old_models(self, days: int = 30) -> int:
        """清理旧模型"""
        try:
            cleaned_space = 0
            cutoff_date = datetime.now() - timedelta(days=days)
            
            access_log_path = self.cache_dir / "access_log.json"
            access_log = {}
            
            if access_log_path.exists():
                async with aiofiles.open(access_log_path, 'r') as f:
                    content = await f.read()
                    access_log = json.loads(content)
            
            # 找出长时间未使用的模型
            models_to_remove = []
            for model_name, info in access_log.items():
                last_access = info.get("last_access")
                if last_access:
                    last_access_date = datetime.fromisoformat(last_access)
                    if last_access_date < cutoff_date:
                        models_to_remove.append(model_name)
            
            # 删除旧模型
            for model_name in models_to_remove:
                if model_name not in self.loaded_models:  # 不删除已加载的模型
                    model_path = self.cache_dir / model_name
                    if model_path.exists():
                        # 计算模型大小
                        size = sum(f.stat().st_size for f in model_path.rglob('*') if f.is_file())
                        
                        # 删除模型
                        shutil.rmtree(model_path)
                        cleaned_space += size
                        
                        # 从访问日志中删除
                        del access_log[model_name]
                        
                        logger.info(f"清理旧模型: {model_name}, 释放空间: {size / (1024**3):.2f}GB")
            
            # 更新访问日志
            if models_to_remove:
                async with aiofiles.open(access_log_path, 'w') as f:
                    await f.write(json.dumps(access_log, indent=2))
            
            logger.info(f"清理完成，释放空间: {cleaned_space / (1024**3):.2f}GB")
            return cleaned_space
            
        except Exception as e:
            logger.error(f"清理旧模型失败: {str(e)}")
            return 0
    
    async def get_cache_stats(self) -> Dict:
        """获取缓存统计信息"""
        try:
            # 计算缓存大小
            total_size = 0
            model_count = 0
            
            for model_dir in self.cache_dir.iterdir():
                if model_dir.is_dir() and model_dir.name in self.model_registry:
                    size = sum(f.stat().st_size for f in model_dir.rglob('*') if f.is_file())
                    total_size += size
                    model_count += 1
            
            # 获取磁盘使用情况
            disk_usage = shutil.disk_usage(self.cache_dir)
            
            # 获取已加载模型数量
            loaded_count = len(self.loaded_models)
            
            return {
                "total_models": model_count,
                "loaded_models": loaded_count,
                "total_cache_size": total_size,
                "total_cache_size_gb": round(total_size / (1024**3), 2),
                "max_cache_size": self.max_cache_size,
                "max_cache_size_gb": round(self.max_cache_size / (1024**3), 2),
                "cache_usage_percent": round((total_size / self.max_cache_size) * 100, 2),
                "disk_total": disk_usage.total,
                "disk_free": disk_usage.free,
                "disk_used": disk_usage.used,
                "disk_usage_percent": round((disk_usage.used / disk_usage.total) * 100, 2),
                "cache_dir": str(self.cache_dir)
            }
            
        except Exception as e:
            logger.error(f"获取缓存统计失败: {str(e)}")
            return {}
    
    def add_peer_node(self, peer_address: str):
        """添加P2P节点"""
        if peer_address not in self.peer_nodes:
            self.peer_nodes.append(peer_address)
            logger.info(f"添加P2P节点: {peer_address}")
    
    def remove_peer_node(self, peer_address: str):
        """移除P2P节点"""
        if peer_address in self.peer_nodes:
            self.peer_nodes.remove(peer_address)
            logger.info(f"移除P2P节点: {peer_address}")
    
    async def get_model_info(self, model_name: str) -> Optional[Dict]:
        """获取模型信息"""
        if model_name not in self.model_registry:
            return None
        
        model_info = self.model_registry[model_name].copy()
        
        # 添加缓存状态
        model_path = self.cache_dir / model_name
        model_info["cached"] = model_path.exists()
        model_info["loaded"] = model_name in self.loaded_models
        
        # 添加访问统计
        access_log_path = self.cache_dir / "access_log.json"
        if access_log_path.exists():
            try:
                async with aiofiles.open(access_log_path, 'r') as f:
                    content = await f.read()
                    access_log = json.loads(content)
                    if model_name in access_log:
                        model_info["access_stats"] = access_log[model_name]
            except Exception:
                pass
        
        return model_info

if __name__ == "__main__":
    # 测试模型管理器
    async def test_model_manager():
        manager = ModelManager()
        
        # 测试获取缓存统计
        stats = await manager.get_cache_stats()
        print(f"缓存统计: {stats}")
        
        # 测试获取模型信息
        model_info = await manager.get_model_info("stable-diffusion-v1-5")
        print(f"模型信息: {model_info}")
        
        # 测试列出缓存模型
        cached_models = await manager.list_cached_models()
        print(f"缓存模型: {cached_models}")
    
    asyncio.run(test_model_manager())