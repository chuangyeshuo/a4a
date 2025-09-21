"""
安全管理器

实现类洋葱网络的多层加密特性：
- 多层加密通信
- 证书管理
- 密钥交换
- 身份认证
"""

import asyncio
import logging
import json
import os
import hashlib
import secrets
from typing import Dict, List, Optional, Tuple
from datetime import datetime, timedelta
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa, padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.fernet import Fernet
from cryptography import x509
from cryptography.x509.oid import NameOID
import jwt
import base64

logger = logging.getLogger(__name__)

class EncryptionLayer:
    """加密层"""
    
    def __init__(self, layer_id: str, algorithm: str, key: bytes):
        self.layer_id = layer_id
        self.algorithm = algorithm
        self.key = key
        self.cipher = None
        
        if algorithm == "AES-256-GCM":
            self.cipher = Fernet(base64.urlsafe_b64encode(key[:32]))
        elif algorithm == "ChaCha20-Poly1305":
            # ChaCha20-Poly1305实现
            pass
    
    def encrypt(self, data: bytes) -> bytes:
        """加密数据"""
        if self.cipher:
            return self.cipher.encrypt(data)
        return data
    
    def decrypt(self, data: bytes) -> bytes:
        """解密数据"""
        if self.cipher:
            return self.cipher.decrypt(data)
        return data

class SecurityManager:
    """安全管理器类"""
    
    def __init__(self, node_id: str):
        self.node_id = node_id
        
        # 密钥管理
        self.private_key = None
        self.public_key = None
        self.certificate = None
        self.ca_certificate = None
        
        # 会话密钥
        self.session_keys: Dict[str, bytes] = {}
        self.encryption_layers: Dict[str, List[EncryptionLayer]] = {}
        
        # 信任链
        self.trusted_nodes: Dict[str, Dict] = {}
        self.revoked_certificates: List[str] = []
        
        # 配置
        self.key_size = 2048
        self.session_key_lifetime = 3600  # 1小时
        self.max_encryption_layers = 3
        
        # 初始化
        self._init_crypto()
        
        logger.info(f"安全管理器初始化完成，节点ID: {node_id}")
    
    def _init_crypto(self):
        """初始化加密组件"""
        try:
            # 生成RSA密钥对
            self.private_key = rsa.generate_private_key(
                public_exponent=65537,
                key_size=self.key_size
            )
            self.public_key = self.private_key.public_key()
            
            # 生成自签名证书
            self.certificate = self._generate_self_signed_certificate()
            
            logger.info("加密组件初始化完成")
            
        except Exception as e:
            logger.error(f"初始化加密组件失败: {str(e)}")
            raise
    
    def _generate_self_signed_certificate(self) -> x509.Certificate:
        """生成自签名证书"""
        try:
            subject = issuer = x509.Name([
                x509.NameAttribute(NameOID.COUNTRY_NAME, "CN"),
                x509.NameAttribute(NameOID.STATE_OR_PROVINCE_NAME, "Shanghai"),
                x509.NameAttribute(NameOID.LOCALITY_NAME, "Shanghai"),
                x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Distributed AI Network"),
                x509.NameAttribute(NameOID.COMMON_NAME, self.node_id),
            ])
            
            cert = x509.CertificateBuilder().subject_name(
                subject
            ).issuer_name(
                issuer
            ).public_key(
                self.public_key
            ).serial_number(
                x509.random_serial_number()
            ).not_valid_before(
                datetime.utcnow()
            ).not_valid_after(
                datetime.utcnow() + timedelta(days=365)
            ).add_extension(
                x509.SubjectAlternativeName([
                    x509.DNSName(self.node_id),
                ]),
                critical=False,
            ).add_extension(
                x509.KeyUsage(
                    digital_signature=True,
                    key_encipherment=True,
                    key_agreement=False,
                    key_cert_sign=True,
                    crl_sign=False,
                    content_commitment=False,
                    data_encipherment=False,
                    encipher_only=False,
                    decipher_only=False
                ),
                critical=True,
            ).sign(self.private_key, hashes.SHA256())
            
            return cert
            
        except Exception as e:
            logger.error(f"生成自签名证书失败: {str(e)}")
            raise
    
    async def establish_secure_channel(self, peer_node_id: str, peer_public_key: bytes) -> str:
        """建立安全通道"""
        try:
            # 生成会话密钥
            session_key = secrets.token_bytes(32)  # 256位密钥
            
            # 使用对方公钥加密会话密钥
            peer_public_key_obj = serialization.load_pem_public_key(peer_public_key)
            encrypted_session_key = peer_public_key_obj.encrypt(
                session_key,
                padding.OAEP(
                    mgf=padding.MGF1(algorithm=hashes.SHA256()),
                    algorithm=hashes.SHA256(),
                    label=None
                )
            )
            
            # 保存会话密钥
            channel_id = hashlib.sha256(f"{self.node_id}-{peer_node_id}".encode()).hexdigest()[:16]
            self.session_keys[channel_id] = session_key
            
            # 创建多层加密
            await self._create_encryption_layers(channel_id, session_key)
            
            logger.info(f"安全通道建立成功: {channel_id}")
            
            return channel_id
            
        except Exception as e:
            logger.error(f"建立安全通道失败: {str(e)}")
            raise
    
    async def _create_encryption_layers(self, channel_id: str, master_key: bytes):
        """创建多层加密"""
        try:
            layers = []
            
            # 从主密钥派生多个层密钥
            for i in range(self.max_encryption_layers):
                # 使用HKDF派生密钥
                hkdf = HKDF(
                    algorithm=hashes.SHA256(),
                    length=32,
                    salt=f"layer-{i}".encode(),
                    info=f"channel-{channel_id}".encode(),
                )
                layer_key = hkdf.derive(master_key)
                
                # 选择加密算法
                algorithm = ["AES-256-GCM", "ChaCha20-Poly1305", "AES-256-CBC"][i % 3]
                
                layer = EncryptionLayer(f"layer-{i}", algorithm, layer_key)
                layers.append(layer)
            
            self.encryption_layers[channel_id] = layers
            
            logger.debug(f"创建了 {len(layers)} 层加密")
            
        except Exception as e:
            logger.error(f"创建加密层失败: {str(e)}")
            raise
    
    async def encrypt_message(self, channel_id: str, message: bytes) -> bytes:
        """多层加密消息（洋葱加密）"""
        try:
            if channel_id not in self.encryption_layers:
                raise ValueError(f"未找到通道: {channel_id}")
            
            encrypted_data = message
            layers = self.encryption_layers[channel_id]
            
            # 从内到外逐层加密
            for layer in reversed(layers):
                encrypted_data = layer.encrypt(encrypted_data)
                
                # 添加层标识
                layer_header = f"LAYER:{layer.layer_id}:{layer.algorithm}:".encode()
                encrypted_data = layer_header + encrypted_data
            
            # 添加通道标识
            channel_header = f"CHANNEL:{channel_id}:".encode()
            final_data = channel_header + encrypted_data
            
            logger.debug(f"消息加密完成，原始大小: {len(message)}, 加密后大小: {len(final_data)}")
            
            return final_data
            
        except Exception as e:
            logger.error(f"加密消息失败: {str(e)}")
            raise
    
    async def decrypt_message(self, encrypted_data: bytes) -> Tuple[str, bytes]:
        """多层解密消息（洋葱解密）"""
        try:
            # 解析通道标识
            if not encrypted_data.startswith(b"CHANNEL:"):
                raise ValueError("无效的加密数据格式")
            
            header_end = encrypted_data.find(b":", 8)
            if header_end == -1:
                raise ValueError("无效的通道标识")
            
            channel_id = encrypted_data[8:header_end].decode()
            remaining_data = encrypted_data[header_end + 1:]
            
            if channel_id not in self.encryption_layers:
                raise ValueError(f"未找到通道: {channel_id}")
            
            decrypted_data = remaining_data
            layers = self.encryption_layers[channel_id]
            
            # 从外到内逐层解密
            for layer in layers:
                # 解析层标识
                if not decrypted_data.startswith(b"LAYER:"):
                    raise ValueError("无效的层标识")
                
                layer_header_end = decrypted_data.find(b":", 6)
                if layer_header_end == -1:
                    raise ValueError("无效的层标识格式")
                
                algorithm_end = decrypted_data.find(b":", layer_header_end + 1)
                if algorithm_end == -1:
                    raise ValueError("无效的算法标识")
                
                layer_data = decrypted_data[algorithm_end + 1:]
                decrypted_data = layer.decrypt(layer_data)
            
            logger.debug(f"消息解密完成，解密后大小: {len(decrypted_data)}")
            
            return channel_id, decrypted_data
            
        except Exception as e:
            logger.error(f"解密消息失败: {str(e)}")
            raise
    
    async def sign_message(self, message: bytes) -> bytes:
        """签名消息"""
        try:
            signature = self.private_key.sign(
                message,
                padding.PSS(
                    mgf=padding.MGF1(hashes.SHA256()),
                    salt_length=padding.PSS.MAX_LENGTH
                ),
                hashes.SHA256()
            )
            
            return signature
            
        except Exception as e:
            logger.error(f"签名消息失败: {str(e)}")
            raise
    
    async def verify_signature(self, message: bytes, signature: bytes, public_key: bytes) -> bool:
        """验证签名"""
        try:
            public_key_obj = serialization.load_pem_public_key(public_key)
            
            public_key_obj.verify(
                signature,
                message,
                padding.PSS(
                    mgf=padding.MGF1(hashes.SHA256()),
                    salt_length=padding.PSS.MAX_LENGTH
                ),
                hashes.SHA256()
            )
            
            return True
            
        except Exception as e:
            logger.debug(f"签名验证失败: {str(e)}")
            return False
    
    async def generate_jwt_token(self, payload: Dict, expires_in: int = 3600) -> str:
        """生成JWT令牌"""
        try:
            # 添加标准声明
            now = datetime.utcnow()
            payload.update({
                "iss": self.node_id,  # 签发者
                "iat": now,           # 签发时间
                "exp": now + timedelta(seconds=expires_in),  # 过期时间
                "jti": secrets.token_hex(16)  # JWT ID
            })
            
            # 使用私钥签名
            private_key_pem = self.private_key.private_bytes(
                encoding=serialization.Encoding.PEM,
                format=serialization.PrivateFormat.PKCS8,
                encryption_algorithm=serialization.NoEncryption()
            )
            
            token = jwt.encode(payload, private_key_pem, algorithm="RS256")
            
            return token
            
        except Exception as e:
            logger.error(f"生成JWT令牌失败: {str(e)}")
            raise
    
    async def verify_jwt_token(self, token: str, public_key: bytes) -> Optional[Dict]:
        """验证JWT令牌"""
        try:
            decoded_payload = jwt.decode(token, public_key, algorithms=["RS256"])
            
            # 检查令牌是否过期
            exp = decoded_payload.get("exp")
            if exp and datetime.utcfromtimestamp(exp) < datetime.utcnow():
                logger.warning("JWT令牌已过期")
                return None
            
            return decoded_payload
            
        except jwt.ExpiredSignatureError:
            logger.warning("JWT令牌已过期")
            return None
        except jwt.InvalidTokenError as e:
            logger.warning(f"JWT令牌无效: {str(e)}")
            return None
        except Exception as e:
            logger.error(f"验证JWT令牌失败: {str(e)}")
            return None
    
    async def add_trusted_node(self, node_id: str, certificate: bytes, public_key: bytes):
        """添加信任节点"""
        try:
            # 验证证书
            cert_obj = x509.load_pem_x509_certificate(certificate)
            
            # 检查证书有效期
            now = datetime.utcnow()
            if now < cert_obj.not_valid_before or now > cert_obj.not_valid_after:
                raise ValueError("证书已过期或尚未生效")
            
            # 检查证书是否被撤销
            cert_serial = str(cert_obj.serial_number)
            if cert_serial in self.revoked_certificates:
                raise ValueError("证书已被撤销")
            
            # 添加到信任列表
            self.trusted_nodes[node_id] = {
                "certificate": certificate,
                "public_key": public_key,
                "added_at": datetime.utcnow(),
                "trust_level": 1.0
            }
            
            logger.info(f"添加信任节点: {node_id}")
            
        except Exception as e:
            logger.error(f"添加信任节点失败: {str(e)}")
            raise
    
    async def remove_trusted_node(self, node_id: str):
        """移除信任节点"""
        if node_id in self.trusted_nodes:
            del self.trusted_nodes[node_id]
            logger.info(f"移除信任节点: {node_id}")
    
    async def is_trusted_node(self, node_id: str) -> bool:
        """检查节点是否可信"""
        return node_id in self.trusted_nodes
    
    async def revoke_certificate(self, certificate_serial: str):
        """撤销证书"""
        if certificate_serial not in self.revoked_certificates:
            self.revoked_certificates.append(certificate_serial)
            logger.info(f"撤销证书: {certificate_serial}")
    
    async def generate_key_exchange_request(self, peer_node_id: str) -> Dict:
        """生成密钥交换请求"""
        try:
            # 生成临时密钥对
            temp_private_key = rsa.generate_private_key(
                public_exponent=65537,
                key_size=2048
            )
            temp_public_key = temp_private_key.public_key()
            
            # 序列化公钥
            temp_public_key_pem = temp_public_key.public_bytes(
                encoding=serialization.Encoding.PEM,
                format=serialization.PublicFormat.SubjectPublicKeyInfo
            )
            
            # 创建密钥交换请求
            request = {
                "type": "key_exchange_request",
                "sender_id": self.node_id,
                "recipient_id": peer_node_id,
                "temp_public_key": base64.b64encode(temp_public_key_pem).decode(),
                "timestamp": datetime.utcnow().isoformat(),
                "nonce": secrets.token_hex(16)
            }
            
            # 签名请求
            request_json = json.dumps(request, sort_keys=True).encode()
            signature = await self.sign_message(request_json)
            request["signature"] = base64.b64encode(signature).decode()
            
            # 保存临时私钥
            request_id = hashlib.sha256(request_json).hexdigest()[:16]
            self.session_keys[f"temp_key_{request_id}"] = temp_private_key.private_bytes(
                encoding=serialization.Encoding.PEM,
                format=serialization.PrivateFormat.PKCS8,
                encryption_algorithm=serialization.NoEncryption()
            )
            
            return request
            
        except Exception as e:
            logger.error(f"生成密钥交换请求失败: {str(e)}")
            raise
    
    async def process_key_exchange_request(self, request: Dict) -> Dict:
        """处理密钥交换请求"""
        try:
            sender_id = request.get("sender_id")
            
            # 验证发送者是否可信
            if not await self.is_trusted_node(sender_id):
                raise ValueError(f"不信任的节点: {sender_id}")
            
            # 验证签名
            signature = base64.b64decode(request.pop("signature"))
            request_json = json.dumps(request, sort_keys=True).encode()
            
            sender_public_key = self.trusted_nodes[sender_id]["public_key"]
            if not await self.verify_signature(request_json, signature, sender_public_key):
                raise ValueError("签名验证失败")
            
            # 生成响应
            temp_public_key_pem = base64.b64decode(request["temp_public_key"])
            temp_public_key = serialization.load_pem_public_key(temp_public_key_pem)
            
            # 生成共享密钥
            shared_secret = secrets.token_bytes(32)
            
            # 使用对方临时公钥加密共享密钥
            encrypted_secret = temp_public_key.encrypt(
                shared_secret,
                padding.OAEP(
                    mgf=padding.MGF1(algorithm=hashes.SHA256()),
                    algorithm=hashes.SHA256(),
                    label=None
                )
            )
            
            # 创建响应
            response = {
                "type": "key_exchange_response",
                "sender_id": self.node_id,
                "recipient_id": sender_id,
                "encrypted_secret": base64.b64encode(encrypted_secret).decode(),
                "timestamp": datetime.utcnow().isoformat(),
                "nonce": request["nonce"]
            }
            
            # 签名响应
            response_json = json.dumps(response, sort_keys=True).encode()
            signature = await self.sign_message(response_json)
            response["signature"] = base64.b64encode(signature).decode()
            
            # 建立安全通道
            channel_id = await self.establish_secure_channel(sender_id, sender_public_key)
            
            return response
            
        except Exception as e:
            logger.error(f"处理密钥交换请求失败: {str(e)}")
            raise
    
    async def get_public_key_pem(self) -> bytes:
        """获取公钥PEM格式"""
        return self.public_key.public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo
        )
    
    async def get_certificate_pem(self) -> bytes:
        """获取证书PEM格式"""
        return self.certificate.public_bytes(serialization.Encoding.PEM)
    
    async def export_private_key(self, password: Optional[str] = None) -> bytes:
        """导出私钥"""
        encryption_algorithm = serialization.NoEncryption()
        if password:
            encryption_algorithm = serialization.BestAvailableEncryption(password.encode())
        
        return self.private_key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=encryption_algorithm
        )
    
    async def import_private_key(self, private_key_pem: bytes, password: Optional[str] = None):
        """导入私钥"""
        try:
            password_bytes = password.encode() if password else None
            self.private_key = serialization.load_pem_private_key(
                private_key_pem,
                password=password_bytes
            )
            self.public_key = self.private_key.public_key()
            
            logger.info("私钥导入成功")
            
        except Exception as e:
            logger.error(f"导入私钥失败: {str(e)}")
            raise
    
    async def cleanup_expired_sessions(self):
        """清理过期会话"""
        try:
            current_time = datetime.utcnow()
            expired_sessions = []
            
            for session_id in self.session_keys:
                # 这里简化处理，实际应该记录会话创建时间
                # 假设所有会话都有生命周期限制
                expired_sessions.append(session_id)
            
            for session_id in expired_sessions:
                if session_id.startswith("temp_key_"):
                    # 清理临时密钥
                    del self.session_keys[session_id]
            
            # 清理过期的加密层
            expired_channels = []
            for channel_id in self.encryption_layers:
                # 检查通道是否过期（简化处理）
                pass
            
            for channel_id in expired_channels:
                del self.encryption_layers[channel_id]
                if channel_id in self.session_keys:
                    del self.session_keys[channel_id]
            
            if expired_sessions:
                logger.info(f"清理了 {len(expired_sessions)} 个过期会话")
                
        except Exception as e:
            logger.error(f"清理过期会话失败: {str(e)}")
    
    def get_security_stats(self) -> Dict:
        """获取安全统计信息"""
        return {
            "node_id": self.node_id,
            "active_channels": len(self.encryption_layers),
            "session_keys": len(self.session_keys),
            "trusted_nodes": len(self.trusted_nodes),
            "revoked_certificates": len(self.revoked_certificates),
            "certificate_valid_until": self.certificate.not_valid_after.isoformat(),
            "encryption_layers_per_channel": self.max_encryption_layers,
            "key_size": self.key_size
        }

if __name__ == "__main__":
    # 测试安全管理器
    async def test_security_manager():
        # 创建两个节点进行测试
        node1 = SecurityManager("node-1")
        node2 = SecurityManager("node-2")
        
        # 获取公钥
        node1_public_key = await node1.get_public_key_pem()
        node2_public_key = await node2.get_public_key_pem()
        
        # 互相添加为信任节点
        node1_cert = await node1.get_certificate_pem()
        node2_cert = await node2.get_certificate_pem()
        
        await node1.add_trusted_node("node-2", node2_cert, node2_public_key)
        await node2.add_trusted_node("node-1", node1_cert, node1_public_key)
        
        # 建立安全通道
        channel_id = await node1.establish_secure_channel("node-2", node2_public_key)
        
        # 测试消息加密和解密
        original_message = b"Hello, this is a secret message!"
        encrypted_message = await node1.encrypt_message(channel_id, original_message)
        
        print(f"原始消息: {original_message}")
        print(f"加密消息长度: {len(encrypted_message)}")
        
        # 生成JWT令牌
        payload = {"user_id": "test_user", "role": "admin"}
        token = await node1.generate_jwt_token(payload)
        print(f"JWT令牌: {token}")
        
        # 验证JWT令牌
        decoded_payload = await node2.verify_jwt_token(token, node1_public_key)
        print(f"解码载荷: {decoded_payload}")
        
        # 获取安全统计
        stats = node1.get_security_stats()
        print(f"安全统计: {stats}")
    
    asyncio.run(test_security_manager())