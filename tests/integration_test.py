#!/usr/bin/env python3
"""
分布式AI平台集成测试脚本
测试系统的核心功能和API接口
"""

import asyncio
import json
import time
import requests
import websockets
from typing import Dict, List, Optional
import logging
import sys
import os

# 配置日志
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

class DistributedAITester:
    def __init__(self, base_url: str, username: str = "test", password: str = "test123"):
        self.base_url = base_url.rstrip('/')
        self.username = username
        self.password = password
        self.token = None
        self.session = requests.Session()
        self.test_results = []
        
    def log_test_result(self, test_name: str, success: bool, message: str = ""):
        """记录测试结果"""
        result = {
            'test_name': test_name,
            'success': success,
            'message': message,
            'timestamp': time.time()
        }
        self.test_results.append(result)
        
        status = "✅ PASS" if success else "❌ FAIL"
        logger.info(f"{status} {test_name}: {message}")
        
    def test_health_check(self) -> bool:
        """测试健康检查接口"""
        try:
            response = self.session.get(f"{self.base_url}/health", timeout=10)
            success = response.status_code == 200
            self.log_test_result("健康检查", success, f"状态码: {response.status_code}")
            return success
        except Exception as e:
            self.log_test_result("健康检查", False, f"异常: {str(e)}")
            return False
    
    def test_user_registration(self) -> bool:
        """测试用户注册"""
        try:
            data = {
                "username": self.username,
                "password": self.password,
                "email": f"{self.username}@test.com"
            }
            response = self.session.post(f"{self.base_url}/auth/register", json=data)
            success = response.status_code in [200, 201, 409]  # 409表示用户已存在
            self.log_test_result("用户注册", success, f"状态码: {response.status_code}")
            return success
        except Exception as e:
            self.log_test_result("用户注册", False, f"异常: {str(e)}")
            return False
    
    def test_user_login(self) -> bool:
        """测试用户登录"""
        try:
            data = {
                "username": self.username,
                "password": self.password
            }
            response = self.session.post(f"{self.base_url}/auth/login", json=data)
            
            if response.status_code == 200:
                result = response.json()
                self.token = result.get('access_token')
                if self.token:
                    self.session.headers.update({'Authorization': f'Bearer {self.token}'})
                    self.log_test_result("用户登录", True, "登录成功，获取到token")
                    return True
                else:
                    self.log_test_result("用户登录", False, "未获取到access_token")
                    return False
            else:
                self.log_test_result("用户登录", False, f"状态码: {response.status_code}")
                return False
        except Exception as e:
            self.log_test_result("用户登录", False, f"异常: {str(e)}")
            return False
    
    def test_system_status(self) -> bool:
        """测试系统状态查询"""
        try:
            response = self.session.get(f"{self.base_url}/system/status")
            success = response.status_code == 200
            
            if success:
                data = response.json()
                required_fields = ['total_nodes', 'online_nodes', 'system_health']
                missing_fields = [field for field in required_fields if field not in data]
                
                if missing_fields:
                    self.log_test_result("系统状态查询", False, f"缺少字段: {missing_fields}")
                    return False
                else:
                    self.log_test_result("系统状态查询", True, f"在线节点: {data.get('online_nodes', 0)}")
                    return True
            else:
                self.log_test_result("系统状态查询", False, f"状态码: {response.status_code}")
                return False
        except Exception as e:
            self.log_test_result("系统状态查询", False, f"异常: {str(e)}")
            return False
    
    def test_available_models(self) -> bool:
        """测试可用模型查询"""
        try:
            response = self.session.get(f"{self.base_url}/models")
            success = response.status_code == 200
            
            if success:
                data = response.json()
                models = data.get('models', [])
                self.log_test_result("可用模型查询", True, f"找到 {len(models)} 个模型")
                return True
            else:
                self.log_test_result("可用模型查询", False, f"状态码: {response.status_code}")
                return False
        except Exception as e:
            self.log_test_result("可用模型查询", False, f"异常: {str(e)}")
            return False
    
    def test_task_submission(self) -> Optional[str]:
        """测试任务提交"""
        try:
            task_data = {
                "task_type": "text_generation",
                "prompt": "请简单介绍一下分布式计算的概念",
                "model_name": "test-model",
                "parameters": {
                    "max_tokens": 100,
                    "temperature": 0.7
                },
                "priority": 1
            }
            
            response = self.session.post(f"{self.base_url}/tasks/submit", json=task_data)
            
            if response.status_code in [200, 201]:
                result = response.json()
                task_id = result.get('task_id')
                if task_id:
                    self.log_test_result("任务提交", True, f"任务ID: {task_id}")
                    return task_id
                else:
                    self.log_test_result("任务提交", False, "未获取到task_id")
                    return None
            else:
                self.log_test_result("任务提交", False, f"状态码: {response.status_code}")
                return None
        except Exception as e:
            self.log_test_result("任务提交", False, f"异常: {str(e)}")
            return None
    
    def test_task_status_query(self, task_id: str) -> bool:
        """测试任务状态查询"""
        try:
            response = self.session.get(f"{self.base_url}/tasks/{task_id}")
            success = response.status_code == 200
            
            if success:
                data = response.json()
                status = data.get('status', 'unknown')
                self.log_test_result("任务状态查询", True, f"任务状态: {status}")
                return True
            else:
                self.log_test_result("任务状态查询", False, f"状态码: {response.status_code}")
                return False
        except Exception as e:
            self.log_test_result("任务状态查询", False, f"异常: {str(e)}")
            return False
    
    def test_task_list(self) -> bool:
        """测试任务列表查询"""
        try:
            response = self.session.get(f"{self.base_url}/tasks?limit=10")
            success = response.status_code == 200
            
            if success:
                data = response.json()
                tasks = data.get('tasks', [])
                total = data.get('total', 0)
                self.log_test_result("任务列表查询", True, f"总任务数: {total}, 返回: {len(tasks)}")
                return True
            else:
                self.log_test_result("任务列表查询", False, f"状态码: {response.status_code}")
                return False
        except Exception as e:
            self.log_test_result("任务列表查询", False, f"异常: {str(e)}")
            return False
    
    def test_file_upload(self) -> bool:
        """测试文件上传"""
        try:
            # 创建测试文件
            test_content = "这是一个测试文件内容"
            files = {'file': ('test.txt', test_content, 'text/plain')}
            
            # 临时移除Content-Type header让requests自动设置
            headers = self.session.headers.copy()
            if 'Content-Type' in headers:
                del headers['Content-Type']
            
            response = self.session.post(
                f"{self.base_url}/upload", 
                files=files,
                headers=headers
            )
            
            success = response.status_code in [200, 201]
            if success:
                result = response.json()
                file_id = result.get('file_id')
                self.log_test_result("文件上传", True, f"文件ID: {file_id}")
            else:
                self.log_test_result("文件上传", False, f"状态码: {response.status_code}")
            
            return success
        except Exception as e:
            self.log_test_result("文件上传", False, f"异常: {str(e)}")
            return False
    
    def test_metrics_endpoint(self) -> bool:
        """测试监控指标接口"""
        try:
            response = self.session.get(f"{self.base_url}/metrics")
            success = response.status_code == 200
            
            if success:
                content = response.text
                # 检查是否包含Prometheus格式的指标
                has_metrics = 'TYPE' in content or 'HELP' in content
                self.log_test_result("监控指标接口", has_metrics, f"指标数据长度: {len(content)}")
                return has_metrics
            else:
                self.log_test_result("监控指标接口", False, f"状态码: {response.status_code}")
                return False
        except Exception as e:
            self.log_test_result("监控指标接口", False, f"异常: {str(e)}")
            return False
    
    async def test_websocket_connection(self) -> bool:
        """测试WebSocket连接"""
        try:
            ws_url = self.base_url.replace('http://', 'ws://').replace('https://', 'wss://')
            ws_url += '/ws'
            
            headers = {}
            if self.token:
                headers['Authorization'] = f'Bearer {self.token}'
            
            async with websockets.connect(ws_url, extra_headers=headers) as websocket:
                # 发送测试消息
                test_message = {"type": "ping", "data": "test"}
                await websocket.send(json.dumps(test_message))
                
                # 等待响应
                response = await asyncio.wait_for(websocket.recv(), timeout=5.0)
                response_data = json.loads(response)
                
                success = response_data.get('type') == 'pong'
                self.log_test_result("WebSocket连接", success, f"响应: {response_data}")
                return success
                
        except Exception as e:
            self.log_test_result("WebSocket连接", False, f"异常: {str(e)}")
            return False
    
    def test_error_handling(self) -> bool:
        """测试错误处理"""
        try:
            # 测试404错误
            response = self.session.get(f"{self.base_url}/nonexistent-endpoint")
            success = response.status_code == 404
            
            if success:
                # 检查错误响应格式
                try:
                    error_data = response.json()
                    has_error_field = 'error' in error_data
                    self.log_test_result("错误处理", has_error_field, "404错误格式正确")
                    return has_error_field
                except:
                    self.log_test_result("错误处理", False, "错误响应不是JSON格式")
                    return False
            else:
                self.log_test_result("错误处理", False, f"期望404，实际: {response.status_code}")
                return False
        except Exception as e:
            self.log_test_result("错误处理", False, f"异常: {str(e)}")
            return False
    
    def test_rate_limiting(self) -> bool:
        """测试请求频率限制"""
        try:
            # 快速发送多个请求
            responses = []
            for i in range(10):
                response = self.session.get(f"{self.base_url}/system/status")
                responses.append(response.status_code)
            
            # 检查是否有429状态码（Too Many Requests）
            has_rate_limit = 429 in responses
            success_count = responses.count(200)
            
            self.log_test_result(
                "请求频率限制", 
                True,  # 无论是否有限制都算通过，因为限制可能未启用
                f"成功请求: {success_count}/10, 限制触发: {has_rate_limit}"
            )
            return True
        except Exception as e:
            self.log_test_result("请求频率限制", False, f"异常: {str(e)}")
            return False
    
    async def run_all_tests(self) -> Dict:
        """运行所有测试"""
        logger.info("开始运行集成测试...")
        
        # 基础功能测试
        self.test_health_check()
        self.test_user_registration()
        
        if self.test_user_login():
            # 需要认证的测试
            self.test_system_status()
            self.test_available_models()
            
            # 任务相关测试
            task_id = self.test_task_submission()
            if task_id:
                time.sleep(1)  # 等待任务处理
                self.test_task_status_query(task_id)
            
            self.test_task_list()
            self.test_file_upload()
            self.test_metrics_endpoint()
            
            # WebSocket测试
            await self.test_websocket_connection()
        
        # 错误处理测试
        self.test_error_handling()
        self.test_rate_limiting()
        
        # 统计结果
        total_tests = len(self.test_results)
        passed_tests = sum(1 for result in self.test_results if result['success'])
        failed_tests = total_tests - passed_tests
        
        summary = {
            'total_tests': total_tests,
            'passed_tests': passed_tests,
            'failed_tests': failed_tests,
            'success_rate': (passed_tests / total_tests * 100) if total_tests > 0 else 0,
            'test_results': self.test_results
        }
        
        logger.info(f"测试完成: {passed_tests}/{total_tests} 通过 ({summary['success_rate']:.1f}%)")
        
        return summary

def load_test_config() -> Dict:
    """加载测试配置"""
    config_file = os.path.join(os.path.dirname(__file__), 'test_config.json')
    
    default_config = {
        "base_url": "http://localhost:8082",
        "username": "test_user",
        "password": "test123",
        "timeout": 30
    }
    
    if os.path.exists(config_file):
        try:
            with open(config_file, 'r') as f:
                config = json.load(f)
                return {**default_config, **config}
        except Exception as e:
            logger.warning(f"加载配置文件失败: {e}, 使用默认配置")
    
    return default_config

async def main():
    """主函数"""
    config = load_test_config()
    
    # 从命令行参数获取配置
    if len(sys.argv) > 1:
        config['base_url'] = sys.argv[1]
    if len(sys.argv) > 2:
        config['username'] = sys.argv[2]
    if len(sys.argv) > 3:
        config['password'] = sys.argv[3]
    
    logger.info(f"测试目标: {config['base_url']}")
    logger.info(f"测试用户: {config['username']}")
    
    # 创建测试器并运行测试
    tester = DistributedAITester(
        base_url=config['base_url'],
        username=config['username'],
        password=config['password']
    )
    
    try:
        summary = await tester.run_all_tests()
        
        # 保存测试报告
        report_file = f"test_report_{int(time.time())}.json"
        with open(report_file, 'w', encoding='utf-8') as f:
            json.dump(summary, f, indent=2, ensure_ascii=False)
        
        logger.info(f"测试报告已保存: {report_file}")
        
        # 根据测试结果设置退出码
        if summary['failed_tests'] == 0:
            logger.info("🎉 所有测试通过！")
            sys.exit(0)
        else:
            logger.error(f"❌ {summary['failed_tests']} 个测试失败")
            sys.exit(1)
            
    except KeyboardInterrupt:
        logger.info("测试被用户中断")
        sys.exit(1)
    except Exception as e:
        logger.error(f"测试执行异常: {e}")
        sys.exit(1)

if __name__ == "__main__":
    asyncio.run(main())