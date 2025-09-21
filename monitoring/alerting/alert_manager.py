
"""
告警管理器

实现智能告警和自愈功能：
- 告警规则管理
- 告警触发和通知
- 自动故障恢复
- 告警抑制和分组
"""

import asyncio
import logging
import json
import time
from typing import Dict, List, Optional, Callable, Any
from datetime import datetime, timedelta
from dataclasses import dataclass, field
from enum import Enum
import aiohttp
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart

logger = logging.getLogger(__name__)

class AlertSeverity(Enum):
    """告警严重级别"""
    CRITICAL = "critical"
    WARNING = "warning"
    INFO = "info"

class AlertStatus(Enum):
    """告警状态"""
    FIRING = "firing"
    RESOLVED = "resolved"
    SUPPRESSED = "suppressed"

@dataclass
class AlertRule:
    """告警规则"""
    name: str
    query: str
    condition: str  # >, <, >=, <=, ==, !=
    threshold: float
    duration: int  # 持续时间（秒）
    severity: AlertSeverity
    description: str
    labels: Dict[str, str] = field(default_factory=dict)
    annotations: Dict[str, str] = field(default_factory=dict)
    enabled: bool = True

@dataclass
class Alert:
    """告警实例"""
    rule_name: str
    severity: AlertSeverity
    status: AlertStatus
    message: str
    labels: Dict[str, str] = field(default_factory=dict)
    annotations: Dict[str, str] = field(default_factory=dict)
    starts_at: datetime = field(default_factory=datetime.now)
    ends_at: Optional[datetime] = None
    value: Optional[float] = None
    fingerprint: str = ""
    
    def __post_init__(self):
        if not self.fingerprint:
            # 生成告警指纹
            import hashlib
            content = f"{self.rule_name}:{json.dumps(self.labels, sort_keys=True)}"
            self.fingerprint = hashlib.md5(content.encode()).hexdigest()

@dataclass
class NotificationChannel:
    """通知渠道"""
    name: str
    type: str  # email, webhook, slack, dingtalk
    config: Dict[str, Any]
    enabled: bool = True

class AlertManager:
    """告警管理器类"""
    
    def __init__(self, node_id: str, prometheus_url: str = "http://localhost:9090"):
        self.node_id = node_id
        self.prometheus_url = prometheus_url
        
        # 告警规则和实例
        self.alert_rules: Dict[str, AlertRule] = {}
        self.active_alerts: Dict[str, Alert] = {}
        self.alert_history: List[Alert] = []
        
        # 通知渠道
        self.notification_channels: Dict[str, NotificationChannel] = {}
        
        # 自愈处理器
        self.healing_handlers: Dict[str, Callable] = {}
        
        # 配置
        self.evaluation_interval = 15  # 15秒评估间隔
        self.max_history_size = 10000
        self.group_wait = 10  # 分组等待时间（秒）
        self.group_interval = 300  # 分组间隔时间（秒）
        self.repeat_interval = 3600  # 重复通知间隔（秒）
        
        # 运行状态
        self.running = False
        
        # 初始化默认规则
        self._init_default_rules()
        
        logger.info(f"告警管理器初始化完成，节点ID: {node_id}")
    
    def _init_default_rules(self):
        """初始化默认告警规则"""
        try:
            default_rules = [
                # 系统资源告警
                AlertRule(
                    name="high_cpu_usage",
                    query=f'avg(node_cpu_usage_percent{{node_id="{self.node_id}"}}) by (node_id)',
                    condition=">",
                    threshold=85.0,
                    duration=300,  # 5分钟
                    severity=AlertSeverity.WARNING,
                    description="CPU使用率过高",
                    labels={"category": "system", "resource": "cpu"},
                    annotations={"summary": "节点CPU使用率超过85%"}
                ),
                AlertRule(
                    name="critical_cpu_usage",
                    query=f'avg(node_cpu_usage_percent{{node_id="{self.node_id}"}}) by (node_id)',
                    condition=">",
                    threshold=95.0,
                    duration=60,  # 1分钟
                    severity=AlertSeverity.CRITICAL,
                    description="CPU使用率严重过高",
                    labels={"category": "system", "resource": "cpu"},
                    annotations={"summary": "节点CPU使用率超过95%，需要立即处理"}
                ),
                AlertRule(
                    name="high_memory_usage",
                    query=f'node_memory_usage_percent{{node_id="{self.node_id}"}}',
                    condition=">",
                    threshold=80.0,
                    duration=300,
                    severity=AlertSeverity.WARNING,
                    description="内存使用率过高",
                    labels={"category": "system", "resource": "memory"},
                    annotations={"summary": "节点内存使用率超过80%"}
                ),
                AlertRule(
                    name="critical_memory_usage",
                    query=f'node_memory_usage_percent{{node_id="{self.node_id}"}}',
                    condition=">",
                    threshold=90.0,
                    duration=60,
                    severity=AlertSeverity.CRITICAL,
                    description="内存使用率严重过高",
                    labels={"category": "system", "resource": "memory"},
                    annotations={"summary": "节点内存使用率超过90%，可能导致系统不稳定"}
                ),
                AlertRule(
                    name="high_disk_usage",
                    query=f'avg(node_disk_usage_percent{{node_id="{self.node_id}"}}) by (node_id)',
                    condition=">",
                    threshold=85.0,
                    duration=600,  # 10分钟
                    severity=AlertSeverity.WARNING,
                    description="磁盘使用率过高",
                    labels={"category": "system", "resource": "disk"},
                    annotations={"summary": "节点磁盘使用率超过85%"}
                ),
                AlertRule(
                    name="critical_disk_usage",
                    query=f'avg(node_disk_usage_percent{{node_id="{self.node_id}"}}) by (node_id)',
                    condition=">",
                    threshold=95.0,
                    duration=300,
                    severity=AlertSeverity.CRITICAL,
                    description="磁盘使用率严重过高",
                    labels={"category": "system", "resource": "disk"},
                    annotations={"summary": "节点磁盘使用率超过95%，可能导致服务中断"}
                ),
                
                # GPU告警
                AlertRule(
                    name="high_gpu_usage",
                    query=f'avg(node_gpu_usage_percent{{node_id="{self.node_id}"}}) by (node_id)',
                    condition=">",
                    threshold=90.0,
                    duration=300,
                    severity=AlertSeverity.WARNING,
                    description="GPU使用率过高",
                    labels={"category": "system", "resource": "gpu"},
                    annotations={"summary": "节点GPU使用率超过90%"}
                ),
                AlertRule(
                    name="high_gpu_temperature",
                    query=f'max(node_gpu_temperature_celsius{{node_id="{self.node_id}"}}) by (node_id)',
                    condition=">",
                    threshold=80.0,
                    duration=180,  # 3分钟
                    severity=AlertSeverity.WARNING,
                    description="GPU温度过高",
                    labels={"category": "system", "resource": "gpu"},
                    annotations={"summary": "节点GPU温度超过80°C"}
                ),
                
                # 应用告警
                AlertRule(
                    name="high_task_failure_rate",
                    query=f'rate(ai_tasks_total{{node_id="{self.node_id}",status="failed"}}[5m]) / rate(ai_tasks_total{{node_id="{self.node_id}"}}[5m])',
                    condition=">",
                    threshold=0.1,  # 10%失败率
                    duration=300,
                    severity=AlertSeverity.WARNING,
                    description="任务失败率过高",
                    labels={"category": "application", "component": "task"},
                    annotations={"summary": "AI任务失败率超过10%"}
                ),
                AlertRule(
                    name="task_queue_backlog",
                    query=f'ai_task_queue_size{{node_id="{self.node_id}",queue_type="pending"}}',
                    condition=">",
                    threshold=50.0,
                    duration=600,
                    severity=AlertSeverity.WARNING,
                    description="任务队列积压",
                    labels={"category": "application", "component": "queue"},
                    annotations={"summary": "待处理任务队列超过50个"}
                ),
                
                # 网络告警
                AlertRule(
                    name="low_p2p_peers",
                    query=f'p2p_peers_connected{{node_id="{self.node_id}"}}',
                    condition="<",
                    threshold=3.0,
                    duration=300,
                    severity=AlertSeverity.WARNING,
                    description="P2P连接节点数过少",
                    labels={"category": "network", "component": "p2p"},
                    annotations={"summary": "P2P连接节点数少于3个，可能影响数据传输"}
                ),
                
                # 节点健康告警
                AlertRule(
                    name="node_down",
                    query=f'up{{job="node-exporter",instance=~".*{self.node_id}.*"}}',
                    condition="==",
                    threshold=0.0,
                    duration=60,
                    severity=AlertSeverity.CRITICAL,
                    description="节点离线",
                    labels={"category": "availability", "component": "node"},
                    annotations={"summary": "节点已离线，无法提供服务"}
                )
            ]
            
            for rule in default_rules:
                self.alert_rules[rule.name] = rule
            
            logger.info(f"初始化了 {len(default_rules)} 个默认告警规则")
            
        except Exception as e:
            logger.error(f"初始化默认告警规则失败: {str(e)}")
    
    async def start_alerting(self):
        """启动告警系统"""
        try:
            self.running = True
            
            # 启动告警评估任务
            tasks = [
                asyncio.create_task(self._evaluation_loop()),
                asyncio.create_task(self._notification_loop()),
                asyncio.create_task(self._healing_loop())
            ]
            
            logger.info("告警系统启动成功")
            
            # 等待任务完成
            await asyncio.gather(*tasks)
            
        except Exception as e:
            logger.error(f"启动告警系统失败: {str(e)}")
            raise
    
    async def stop_alerting(self):
        """停止告警系统"""
        try:
            self.running = False
            logger.info("告警系统已停止")
            
        except Exception as e:
            logger.error(f"停止告警系统失败: {str(e)}")
    
    async def _evaluation_loop(self):
        """告警评估循环"""
        while self.running:
            try:
                await self._evaluate_rules()
                await asyncio.sleep(self.evaluation_interval)
                
            except Exception as e:
                logger.error(f"告警评估失败: {str(e)}")
                await asyncio.sleep(self.evaluation_interval)
    
    async def _evaluate_rules(self):
        """评估告警规则"""
        try:
            for rule_name, rule in self.alert_rules.items():
                if not rule.enabled:
                    continue
                
                try:
                    await self._evaluate_single_rule(rule)
                except Exception as e:
                    logger.error(f"评估规则 {rule_name} 失败: {str(e)}")
            
        except Exception as e:
            logger.error(f"评估告警规则失败: {str(e)}")
    
    async def _evaluate_single_rule(self, rule: AlertRule):
        """评估单个告警规则"""
        try:
            # 查询指标值
            result = await self._query_prometheus(rule.query)
            
            if not result or result.get('status') != 'success':
                return
            
            data = result.get('data', {})
            results = data.get('result', [])
            
            for metric_result in results:
                value = float(metric_result['value'][1])
                labels = metric_result.get('metric', {})
                
                # 评估条件
                condition_met = self._evaluate_condition(value, rule.condition, rule.threshold)
                
                # 生成告警指纹
                fingerprint_content = f"{rule.name}:{json.dumps(labels, sort_keys=True)}"
                fingerprint = hashlib.md5(fingerprint_content.encode()).hexdigest()
                
                if condition_met:
                    # 条件满足，检查是否需要触发告警
                    await self._handle_alert_firing(rule, labels, value, fingerprint)
                else:
                    # 条件不满足，检查是否需要解决告警
                    await self._handle_alert_resolved(rule, fingerprint)
            
        except Exception as e:
            logger.error(f"评估规则 {rule.name} 失败: {str(e)}")
    
    def _evaluate_condition(self, value: float, condition: str, threshold: float) -> bool:
        """评估条件"""
        if condition == ">":
            return value > threshold
        elif condition == ">=":
            return value >= threshold
        elif condition == "<":
            return value < threshold
        elif condition == "<=":
            return value <= threshold
        elif condition == "==":
            return value == threshold
        elif condition == "!=":
            return value != threshold
        else:
            logger.warning(f"未知条件: {condition}")
            return False
    
    async def _handle_alert_firing(self, rule: AlertRule, labels: Dict, value: float, fingerprint: str):
        """处理告警触发"""
        try:
            current_time = datetime.now()
            
            if fingerprint in self.active_alerts:
                # 更新现有告警
                alert = self.active_alerts[fingerprint]
                alert.value = value
                
                # 检查是否达到持续时间要求
                if (current_time - alert.starts_at).total_seconds() >= rule.duration:
                    if alert.status != AlertStatus.FIRING:
                        alert.status = AlertStatus.FIRING
                        await self._trigger_alert(alert)
            else:
                # 创建新告警
                alert = Alert(
                    rule_name=rule.name,
                    severity=rule.severity,
                    status=AlertStatus.FIRING if rule.duration == 0 else AlertStatus.SUPPRESSED,
                    message=rule.description,
                    labels={**labels, **rule.labels},
                    annotations=rule.annotations,
                    value=value,
                    fingerprint=fingerprint
                )
                
                self.active_alerts[fingerprint] = alert
                
                # 如果没有持续时间要求，立即触发
                if rule.duration == 0:
                    await self._trigger_alert(alert)
            
        except Exception as e:
            logger.error(f"处理告警触发失败: {str(e)}")
    
    async def _handle_alert_resolved(self, rule: AlertRule, fingerprint: str):
        """处理告警解决"""
        try:
            if fingerprint in self.active_alerts:
                alert = self.active_alerts[fingerprint]
                
                if alert.status == AlertStatus.FIRING:
                    alert.status = AlertStatus.RESOLVED
                    alert.ends_at = datetime.now()
                    
                    await self._resolve_alert(alert)
                
                # 移动到历史记录
                self.alert_history.append(alert)
                del self.active_alerts[fingerprint]
                
                # 限制历史记录大小
                if len(self.alert_history) > self.max_history_size:
                    self.alert_history = self.alert_history[-self.max_history_size:]
            
        except Exception as e:
            logger.error(f"处理告警解决失败: {str(e)}")
    
    async def _trigger_alert(self, alert: Alert):
        """触发告警"""
        try:
            logger.warning(f"告警触发: {alert.rule_name} - {alert.message}")
            
            # 发送通知
            await self._send_notifications(alert)
            
            # 尝试自愈
            await self._attempt_healing(alert)
            
        except Exception as e:
            logger.error(f"触发告警失败: {str(e)}")
    
    async def _resolve_alert(self, alert: Alert):
        """解决告警"""
        try:
            logger.info(f"告警解决: {alert.rule_name} - {alert.message}")
            
            # 发送解决通知
            await self._send_resolution_notifications(alert)
            
        except Exception as e:
            logger.error(f"解决告警失败: {str(e)}")
    
    async def _notification_loop(self):
        """通知循环"""
        while self.running:
            try:
                # 处理分组通知
                await self._process_grouped_notifications()
                await asyncio.sleep(self.group_wait)
                
            except Exception as e:
                logger.error(f"通知循环失败: {str(e)}")
                await asyncio.sleep(self.group_wait)
    
    async def _process_grouped_notifications(self):
        """处理分组通知"""
        try:
            # 按标签分组告警
            groups = {}
            
            for alert in self.active_alerts.values():
                if alert.status == AlertStatus.FIRING:
                    # 使用category标签分组
                    group_key = alert.labels.get('category', 'default')
                    
                    if group_key not in groups:
                        groups[group_key] = []
                    
                    groups[group_key].append(alert)
            
            # 发送分组通知
            for group_key, alerts in groups.items():
                if len(alerts) > 1:
                    await self._send_grouped_notifications(group_key, alerts)
            
        except Exception as e:
            logger.error(f"处理分组通知失败: {str(e)}")
    
    async def _send_notifications(self, alert: Alert):
        """发送通知"""
        try:
            for channel_name, channel in self.notification_channels.items():
                if not channel.enabled:
                    continue
                
                try:
                    await self._send_notification_to_channel(alert, channel)
                except Exception as e:
                    logger.error(f"发送通知到 {channel_name} 失败: {str(e)}")
            
        except Exception as e:
            logger.error(f"发送通知失败: {str(e)}")
    
    async def _send_notification_to_channel(self, alert: Alert, channel: NotificationChannel):
        """发送通知到指定渠道"""
        try:
            if channel.type == "email":
                await self._send_email_notification(alert, channel.config)
            elif channel.type == "webhook":
                await self._send_webhook_notification(alert, channel.config)
            elif channel.type == "slack":
                await self._send_slack_notification(alert, channel.config)
            elif channel.type == "dingtalk":
                await self._send_dingtalk_notification(alert, channel.config)
            else:
                logger.warning(f"不支持的通知渠道类型: {channel.type}")
            
        except Exception as e:
            logger.error(f"发送通知到渠道失败: {str(e)}")
    
    async def _send_email_notification(self, alert: Alert, config: Dict):
        """发送邮件通知"""
        try:
            smtp_server = config.get("smtp_server")
            smtp_port = config.get("smtp_port", 587)
            username = config.get("username")
            password = config.get("password")
            to_emails = config.get("to_emails", [])
            
            if not all([smtp_server, username, password, to_emails]):
                logger.error("邮件配置不完整")
                return
            
            # 创建邮件内容
            subject = f"[{alert.severity.value.upper()}] {alert.rule_name}"
            
            body = f"""
告警详情:
- 规则: {alert.rule_name}
- 严重级别: {alert.severity.value}
- 描述: {alert.message}
- 节点: {self.node_id}
- 触发时间: {alert.starts_at}
- 当前值: {alert.value}

标签:
{json.dumps(alert.labels, indent=2)}

注释:
{json.dumps(alert.annotations, indent=2)}
            """
            
            # 发送邮件
            msg = MIMEMultipart()
            msg['From'] = username
            msg['To'] = ', '.join(to_emails)
            msg['Subject'] = subject
            
            msg.attach(MIMEText(body, 'plain', 'utf-8'))
            
            server = smtplib.SMTP(smtp_server, smtp_port)
            server.starttls()
            server.login(username, password)
            server.send_message(msg)
            server.quit()
            
            logger.info(f"邮件通知发送成功: {alert.rule_name}")
            
        except Exception as e:
            logger.error(f"发送邮件通知失败: {str(e)}")
    
    async def _send_webhook_notification(self, alert: Alert, config: Dict):
        """发送Webhook通知"""
        try:
            url = config.get("url")
            headers = config.get("headers", {})
            
            if not url:
                logger.error("Webhook URL未配置")
                return
            
            # 构建通知数据
            notification_data = {
                "alert": {
                    "rule_name": alert.rule_name,
                    "severity": alert.severity.value,
                    "status": alert.status.value,
                    "message": alert.message,
                    "labels": alert.labels,
                    "annotations": alert.annotations,
                    "starts_at": alert.starts_at.isoformat(),
                    "value": alert.value,
                    "fingerprint": alert.fingerprint
                },
                "node_id": self.node_id,
                "timestamp": datetime.now().isoformat()
            }
            
            # 发送HTTP请求
            async with aiohttp.ClientSession() as session:
                async with session.post(
                    url,
                    json=notification_data,
                    headers=headers,
                    timeout=aiohttp.ClientTimeout(total=10)
                ) as response:
                    if response.status == 200:
                        logger.info(f"Webhook通知发送成功: {alert.rule_name}")
                    else:
                        logger.error(f"Webhook通知发送失败: {response.status}")
            
        except Exception as e:
            logger.error(f"发送Webhook通知失败: {str(e)}")
    
    async def _send_slack_notification(self, alert: Alert, config: Dict):
        """发送Slack通知"""
        try:
            webhook_url = config.get("webhook_url")
            channel = config.get("channel", "#alerts")
            
            if not webhook_url:
                logger.error("Slack Webhook URL未配置")
                return
            
            # 构建Slack消息
            color = {
                AlertSeverity.CRITICAL: "danger",
                AlertSeverity.WARNING: "warning",
                AlertSeverity.INFO: "good"
            }.get(alert.severity, "warning")
            
            slack_data = {
                "channel": channel,
                "username": "AlertManager",
                "icon_emoji": ":warning:",
                "attachments": [{
                    "color": color,
                    "title": f"[{alert.severity.value.upper()}] {alert.rule_name}",
                    "text": alert.message,
                    "fields": [
                        {"title": "节点", "value": self.node_id, "short": True},
                        {"title": "当前值", "value": str(alert.value), "short": True},
                        {"title": "触发时间", "value": alert.starts_at.strftime("%Y-%m-%d %H:%M:%S"), "short": True}
                    ],
                    "ts": int(alert.starts_at.timestamp())
                }]
            }
            
            # 发送到Slack
            async with aiohttp.ClientSession() as session:
                async with session.post(
                    webhook_url,
                    json=slack_data,
                    timeout=aiohttp.ClientTimeout(total=10)
                ) as response:
                    if response.status == 200:
                        logger.info(f"Slack通知发送成功: {alert.rule_name}")
                    else:
                        logger.error(f"Slack通知发送失败: {response.status}")
            
        except Exception as e:
            logger.error(f"发送Slack通知失败: {str(e)}")
    
    async def _send_dingtalk_notification(self, alert: Alert, config: Dict):
        """发送钉钉通知"""
        try:
            webhook_url = config.get("webhook_url")
            secret = config.get("secret")
            
            if not webhook_url:
                logger.error("钉钉Webhook URL未配置")
                return
            
            # 构建钉钉消息
            text = f"""
【{alert.severity.value.upper()}】{alert.rule_name}

描述: {alert.message}
节点: {self.node_id}
当前值: {alert.value}
触发时间: {alert.starts_at.strftime("%Y-%m-%d %H:%M:%S")}
            """
            
            dingtalk_data = {
                "msgtype": "text",
                "text": {
                    "content": text.strip()
                }
            }
            
            # 如果配置了签名，添加签名
            if secret:
                import hmac
                import base64
                import urllib.parse
                
                timestamp = str(round(time.time() * 1000))
                secret_enc = secret.encode('utf-8')
                string_to_sign = f'{timestamp}\n{secret}'
                string_to_sign_enc = string_to_sign.encode('utf-8')
                hmac_code = hmac.new(secret_enc, string_to_sign_enc, digestmod=hashlib.sha256).digest()
                sign = urllib.parse.quote_plus(base64.b64encode(hmac_code))
                
                webhook_url = f"{webhook_url}&timestamp={timestamp}&sign={sign}"
            
            # 发送到钉钉
            async with aiohttp.ClientSession() as session:
                async with session.post(
                    webhook_url,
                    json=dingtalk_data,
                    timeout=aiohttp.ClientTimeout(total=10)
                ) as response:
                    if response.status == 200:
                        logger.info(f"钉钉通知发送成功: {alert.rule_name}")
                    else:
                        logger.error(f"钉钉通知发送失败: {response.status}")
            
        except Exception as e:
            logger.error(f"发送钉钉通知失败: {str(e)}")
    
    async def _send_resolution_notifications(self, alert: Alert):
        """发送解决通知"""
        try:
            # 简化处理，只记录日志
            logger.info(f"告警已解决: {alert.rule_name}")
            
        except Exception as e:
            logger.error(f"发送解决通知失败: {str(e)}")
    
    async def _send_grouped_notifications(self, group_key: str, alerts: List[Alert]):
        """发送分组通知"""
        try:
            logger.info(f"发送分组通知: {group_key}, 告警数量: {len(alerts)}")
            
            # 实现分组通知逻辑
            logger.info(f"发送分组通知: {group_key}, 包含 {len(alerts)} 个告警")
            
            # 构建分组通知内容
            group_message = f"告警分组: {group_key}\n"
            group_message += f"包含 {len(alerts)} 个告警:\n"
            
            for alert in alerts:
                group_message += f"- {alert.rule_name}: {alert.message}\n"
            
            # 发送到所有通知渠道
            for channel in self.notification_channels.values():
                if channel.enabled:
                    try:
                        # 创建分组告警对象
                        group_alert = Alert(
                            rule_name=f"group_{group_key}",
                            severity=max([alert.severity for alert in alerts], key=lambda x: x.value),
                            status=AlertStatus.FIRING,
                            message=group_message,
                            labels={"group": group_key, "count": str(len(alerts))}
                        )
                        await self._send_notification_to_channel(group_alert, channel)
                    except Exception as e:
                        logger.error(f"发送分组通知失败: {channel.name}, {str(e)}")
            
        except Exception as e:
            logger.error(f"发送分组通知失败: {str(e)}")
    
    async def _healing_loop(self):
        """自愈循环"""
        while self.running:
            try:
                await self._process_healing()
                await asyncio.sleep(30)  # 30秒检查一次
                
            except Exception as e:
                logger.error(f"自愈循环失败: {str(e)}")
                await asyncio.sleep(30)
    
    async def _process_healing(self):
        """处理自愈"""
        try:
            for alert in self.active_alerts.values():
                if alert.status == AlertStatus.FIRING:
                    await self._attempt_healing(alert)
            
        except Exception as e:
            logger.error(f"处理自愈失败: {str(e)}")
    
    async def _attempt_healing(self, alert: Alert):
        """尝试自愈"""
        try:
            rule_name = alert.rule_name
            
            if rule_name in self.healing_handlers:
                handler = self.healing_handlers[rule_name]
                try:
                    await handler(alert)
                    logger.info(f"自愈处理完成: {rule_name}")
                except Exception as e:
                    logger.error(f"自愈处理失败: {rule_name}, {str(e)}")
            else:
                # 默认自愈策略
                await self._default_healing_strategy(alert)
            
        except Exception as e:
            logger.error(f"尝试自愈失败: {str(e)}")
    
    async def _default_healing_strategy(self, alert: Alert):
        """默认自愈策略"""
        try:
            rule_name = alert.rule_name
            
            if rule_name == "high_cpu_usage":
                # CPU使用率过高：尝试清理缓存、重启服务
                logger.info("执行CPU自愈策略：清理系统缓存")
                # 这里可以添加具体的清理逻辑
                
            elif rule_name == "high_memory_usage":
                # 内存使用率过高：清理内存、重启应用
                logger.info("执行内存自愈策略：清理内存缓存")
                # 这里可以添加具体的内存清理逻辑
                
            elif rule_name == "high_disk_usage":
                # 磁盘使用率过高：清理临时文件、日志文件
                logger.info("执行磁盘自愈策略：清理临时文件")
                
                # 清理系统临时文件
                import subprocess
                try:
                    # 清理/tmp目录中的旧文件（7天前）
                    subprocess.run(['find', '/tmp', '-type', 'f', '-mtime', '+7', '-delete'],
                                 check=False, capture_output=True)
                    
                    # 清理应用日志文件（保留最近30天）
                    subprocess.run(['find', '/var/log', '-name', '*.log', '-mtime', '+30', '-delete'],
                                 check=False, capture_output=True)
                    
                    # 清理Docker未使用的镜像和容器
                    subprocess.run(['docker', 'system', 'prune', '-f'],
                                 check=False, capture_output=True)
                    
                    logger.info("磁盘清理完成")
                    
                except Exception as cleanup_error:
                    logger.error(f"磁盘清理失败: {cleanup_error}")
                
            elif rule_name == "high_task_failure_rate":
                # 任务失败率过高：重启任务处理器
                logger.info("执行任务自愈策略：重启任务处理器")
                # 这里可以添加具体的重启逻辑
                
            elif rule_name == "low_p2p_peers":
                # P2P连接数过少：尝试重新连接
                logger.info("执行P2P自愈策略：重新连接节点")
                # 这里可以添加具体的重连逻辑
                
        except Exception as e:
            logger.error(f"默认自愈策略执行失败: {str(e)}")
    
    async def _query_prometheus(self, query: str) -> Dict:
        """查询Prometheus"""
        try:
            params = {'query': query}
            
            async with aiohttp.ClientSession() as session:
                async with session.get(
                    f"{self.prometheus_url}/api/v1/query",
                    params=params,
                    timeout=aiohttp.ClientTimeout(total=10)
                ) as response:
                    if response.status == 200:
                        return await response.json()
                    else:
                        logger.error(f"查询Prometheus失败: {response.status}")
                        return {}
            
        except Exception as e:
            logger.error(f"查询Prometheus失败: {str(e)}")
            return {}
    
    def add_alert_rule(self, rule: AlertRule):
        """添加告警规则"""
        self.alert_rules[rule.name] = rule
        logger.info(f"添加告警规则: {rule.name}")
    
    def remove_alert_rule(self, rule_name: str):
        """移除告警规则"""
        if rule_name in self.alert_rules:
            del self.alert_rules[rule_name]
            logger.info(f"移除告警规则: {rule_name}")
    
    def add_notification_channel(self, channel: NotificationChannel):
        """添加通知渠道"""
        self.notification_channels[channel.name] = channel
        logger.info(f"添加通知渠道: {channel.name}")
    
    def remove_notification_channel(self, channel_name: str):
        """移除通知渠道"""
        if channel_name in self.notification_channels:
            del self.notification_channels[channel_name]
            logger.info(f"移除通知渠道: {channel_name}")
    
    def add_healing_handler(self, rule_name: str, handler: Callable):
        """添加自愈处理器"""
        self.healing_handlers[rule_name] = handler
        logger.info(f"添加自愈处理器: {rule_name}")
    
    def remove_healing_handler(self, rule_name: str):
        """移除自愈处理器"""
        if rule_name in self.healing_handlers:
            del self.healing_handlers[rule_name]
            logger.info(f"移除自愈处理器: {rule_name}")
    
    def get_active_alerts(self) -> List[Alert]:
        """获取活跃告警"""
        return list(self.active_alerts.values())
    
    def get_alert_history(self, limit: int = 100) -> List[Alert]:
        """获取告警历史"""
        return self.alert_history[-limit:]
    
    def get_alert_stats(self) -> Dict:
        """获取告警统计"""
        active_alerts = list(self.active_alerts.values())
        
        stats = {
            "node_id": self.node_id,
            "total_rules": len(self.alert_rules),
            "enabled_rules": len([r for r in self.alert_rules.values() if r.enabled]),
            "active_alerts": len(active_alerts),
            "firing_alerts": len([a for a in active_alerts if a.status == AlertStatus.FIRING]),
            "suppressed_alerts": len([a for a in active_alerts if a.status == AlertStatus.SUPPRESSED]),
            "alert_history_size": len(self.alert_history),
            "notification_channels": len(self.notification_channels),
            "healing_handlers": len(self.healing_handlers),
            "running": self.running
        }
        
        # 按严重级别统计
        severity_stats = {}
        for severity in AlertSeverity:
            severity_stats[severity.value] = len([
                a for a in active_alerts if a.severity == severity
            ])
        stats["alerts_by_severity"] = severity_stats
        
        # 按类别统计
        category_stats = {}
        for alert in active_alerts:
            category = alert.labels.get('category', 'unknown')
            category_stats[category] = category_stats.get(category, 0) + 1
        stats["alerts_by_category"] = category_stats
        
        return stats

if __name__ == "__main__":
    # 测试告警管理器
    async def test_alert_manager():
        import hashlib
        
        manager = AlertManager("test-node-1")
        
        # 添加邮件通知渠道（从环境变量获取配置）
        import os
        smtp_server = os.getenv("SMTP_SERVER", "localhost")
        smtp_port = int(os.getenv("SMTP_PORT", "587"))
        smtp_username = os.getenv("SMTP_USERNAME", "alerts@localhost")
        smtp_password = os.getenv("SMTP_PASSWORD", "")
        admin_emails = os.getenv("ADMIN_EMAILS", "admin@localhost").split(",")
        
        email_channel = NotificationChannel(
            name="email",
            type="email",
            config={
                "smtp_server": smtp_server,
                "smtp_port": smtp_port,
                "username": smtp_username,
                "password": smtp_password,
                "to_emails": admin_emails
            }
        )
        manager.add_notification_channel(email_channel)
        
        # 添加Webhook通知渠道（从环境变量获取配置）
        webhook_url = os.getenv("WEBHOOK_URL", "http://localhost:8080/alerts")
        
        webhook_channel = NotificationChannel(
            name="webhook",
            type="webhook",
            config={
                "url": webhook_url,
                "headers": {"Content-Type": "application/json"}
            }
        )
        manager.add_notification_channel(webhook_channel)
        
        # 添加自定义自愈处理器
        async def custom_cpu_healing(alert: Alert):
            logger.info(f"执行自定义CPU自愈策略: {alert.value}")
            # 这里可以添加具体的自愈逻辑
        
        manager.add_healing_handler("high_cpu_usage", custom_cpu_healing)
        
        try:
            # 启动告警系统（后台任务）
            alerting_task = asyncio.create_task(manager.start_alerting())
            
            # 等待一段时间
            await asyncio.sleep(30)
            
            # 获取告警统计
            stats = manager.get_alert_stats()
            print(f"告警统计: {stats}")
            
            # 获取活跃告警
            active_alerts = manager.get_active_alerts()
            print(f"活跃告警数量: {len(active_alerts)}")
            
            # 停止告警系统
            await manager.stop_alerting()
            alerting_task.cancel()
            
        except KeyboardInterrupt:
            logger.info("收到中断信号，停止告警管理器")
            await manager.stop_alerting()
    
    # 配置日志
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
    )
    
    asyncio.run(test_alert_manager())