#!/usr/bin/env python3
"""
分布式AI平台性能测试脚本
测试系统的并发处理能力和响应性能
"""

import asyncio
import aiohttp
import time
import json
import statistics
from typing import List, Dict, Tuple
import logging
import sys
import argparse

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

class PerformanceTester:
    def __init__(self, base_url: str, token: str = None):
        self.base_url = base_url.rstrip('/')
        self.token = token
        self.results = []
        
    async def make_request(self, session: aiohttp.ClientSession, method: str, 
                          endpoint: str, data: dict = None) -> Tuple[float, int, str]:
        """发送HTTP请求并测量响应时间"""
        headers = {}
        if self.token:
            headers['Authorization'] = f'Bearer {self.token}'
        
        start_time = time.time()
        try:
            if method.upper() == 'GET':
                async with session.get(f"{self.base_url}{endpoint}", headers=headers) as response:
                    content = await response.text()
                    end_time = time.time()
                    return (end_time - start_time) * 1000, response.status, content
            elif method.upper() == 'POST':
                headers['Content-Type'] = 'application/json'
                async with session.post(f"{self.base_url}{endpoint}", 
                                      json=data, headers=headers) as response:
                    content = await response.text()
                    end_time = time.time()
                    return (end_time - start_time) * 1000, response.status, content
        except Exception as e:
            end_time = time.time()
            return (end_time - start_time) * 1000, 0, str(e)
    
    async def test_concurrent_requests(self, endpoint: str, method: str = 'GET', 
                                     concurrent_users: int = 10, 
                                     requests_per_user: int = 10,
                                     data: dict = None) -> Dict:
        """测试并发请求性能"""
        logger.info(f"开始并发测试: {concurrent_users} 用户, 每用户 {requests_per_user} 请求")
        
        async def user_requests(session: aiohttp.ClientSession, user_id: int) -> List[Tuple[float, int]]:
            """单个用户的请求序列"""
            user_results = []
            for i in range(requests_per_user):
                response_time, status_code, _ = await self.make_request(session, method, endpoint, data)
                user_results.append((response_time, status_code))
                # 小延迟避免过于密集的请求
                await asyncio.sleep(0.1)
            return user_results
        
        # 创建连接器，限制连接数
        connector = aiohttp.TCPConnector(limit=100, limit_per_host=50)
        timeout = aiohttp.ClientTimeout(total=30)
        
        async with aiohttp.ClientSession(connector=connector, timeout=timeout) as session:
            # 并发执行所有用户的请求
            tasks = [user_requests(session, i) for i in range(concurrent_users)]
            all_results = await asyncio.gather(*tasks)
        
        # 汇总结果
        response_times = []
        status_codes = []
        
        for user_results in all_results:
            for response_time, status_code in user_results:
                response_times.append(response_time)
                status_codes.append(status_code)
        
        # 计算统计数据
        total_requests = len(response_times)
        successful_requests = sum(1 for code in status_codes if 200 <= code < 300)
        failed_requests = total_requests - successful_requests
        
        stats = {
            'endpoint': endpoint,
            'method': method,
            'concurrent_users': concurrent_users,
            'requests_per_user': requests_per_user,
            'total_requests': total_requests,
            'successful_requests': successful_requests,
            'failed_requests': failed_requests,
            'success_rate': (successful_requests / total_requests * 100) if total_requests > 0 else 0,
            'response_times': {
                'min': min(response_times) if response_times else 0,
                'max': max(response_times) if response_times else 0,
                'mean': statistics.mean(response_times) if response_times else 0,
                'median': statistics.median(response_times) if response_times else 0,
                'p95': statistics.quantiles(response_times, n=20)[18] if len(response_times) >= 20 else 0,
                'p99': statistics.quantiles(response_times, n=100)[98] if len(response_times) >= 100 else 0
            }
        }
        
        logger.info(f"并发测试完成: 成功率 {stats['success_rate']:.1f}%, "
                   f"平均响应时间 {stats['response_times']['mean']:.1f}ms")
        
        return stats
    
    async def test_api_endpoints_performance(self) -> List[Dict]:
        """测试各个API端点的性能"""
        test_cases = [
            {
                'name': '健康检查',
                'endpoint': '/health',
                'method': 'GET',
                'concurrent_users': 20,
                'requests_per_user': 5
            },
            {
                'name': '系统状态',
                'endpoint': '/system/status',
                'method': 'GET',
                'concurrent_users': 10,
                'requests_per_user': 10
            },
            {
                'name': '模型列表',
                'endpoint': '/models',
                'method': 'GET',
                'concurrent_users': 5,
                'requests_per_user': 20
            },
            {
                'name': '任务提交',
                'endpoint': '/tasks/submit',
                'method': 'POST',
                'concurrent_users': 5,
                'requests_per_user': 3,
                'data': {
                    'task_type': 'text_generation',
                    'prompt': '性能测试任务',
                    'model_name': 'test-model',
                    'parameters': {'max_tokens': 50}
                }
            },
            {
                'name': '任务列表',
                'endpoint': '/tasks',
                'method': 'GET',
                'concurrent_users': 8,
                'requests_per_user': 5
            }
        ]
        
        results = []
        for test_case in test_cases:
            logger.info(f"测试 {test_case['name']} 性能...")
            
            result = await self.test_concurrent_requests(
                endpoint=test_case['endpoint'],
                method=test_case['method'],
                concurrent_users=test_case['concurrent_users'],
                requests_per_user=test_case['requests_per_user'],
                data=test_case.get('data')
            )
            
            result['test_name'] = test_case['name']
            results.append(result)
            
            # 测试间隔
            await asyncio.sleep(2)
        
        return results
    
    async def test_sustained_load(self, duration_seconds: int = 60) -> Dict:
        """测试持续负载性能"""
        logger.info(f"开始持续负载测试，持续时间: {duration_seconds}秒")
        
        start_time = time.time()
        end_time = start_time + duration_seconds
        
        response_times = []
        status_codes = []
        request_count = 0
        
        connector = aiohttp.TCPConnector(limit=50)
        timeout = aiohttp.ClientTimeout(total=10)
        
        async def continuous_requests():
            nonlocal request_count
            async with aiohttp.ClientSession(connector=connector, timeout=timeout) as session:
                while time.time() < end_time:
                    response_time, status_code, _ = await self.make_request(
                        session, 'GET', '/system/status'
                    )
                    response_times.append(response_time)
                    status_codes.append(status_code)
                    request_count += 1
                    await asyncio.sleep(0.5)  # 每0.5秒一个请求
        
        # 启动多个并发任务
        tasks = [continuous_requests() for _ in range(5)]
        await asyncio.gather(*tasks)
        
        # 计算统计数据
        successful_requests = sum(1 for code in status_codes if 200 <= code < 300)
        
        stats = {
            'test_name': '持续负载测试',
            'duration_seconds': duration_seconds,
            'total_requests': request_count,
            'successful_requests': successful_requests,
            'failed_requests': request_count - successful_requests,
            'requests_per_second': request_count / duration_seconds,
            'success_rate': (successful_requests / request_count * 100) if request_count > 0 else 0,
            'response_times': {
                'min': min(response_times) if response_times else 0,
                'max': max(response_times) if response_times else 0,
                'mean': statistics.mean(response_times) if response_times else 0,
                'median': statistics.median(response_times) if response_times else 0
            }
        }
        
        logger.info(f"持续负载测试完成: RPS {stats['requests_per_second']:.1f}, "
                   f"成功率 {stats['success_rate']:.1f}%")
        
        return stats
    
    async def test_memory_usage_pattern(self) -> Dict:
        """测试内存使用模式（通过大量请求观察）"""
        logger.info("开始内存使用模式测试...")
        
        # 发送大量请求来观察内存使用
        batch_sizes = [10, 50, 100, 200]
        results = {}
        
        for batch_size in batch_sizes:
            logger.info(f"测试批次大小: {batch_size}")
            
            connector = aiohttp.TCPConnector(limit=batch_size)
            timeout = aiohttp.ClientTimeout(total=30)
            
            start_time = time.time()
            
            async with aiohttp.ClientSession(connector=connector, timeout=timeout) as session:
                tasks = []
                for i in range(batch_size):
                    task = self.make_request(session, 'GET', '/system/status')
                    tasks.append(task)
                
                responses = await asyncio.gather(*tasks, return_exceptions=True)
            
            end_time = time.time()
            
            # 统计结果
            successful = sum(1 for r in responses if isinstance(r, tuple) and 200 <= r[1] < 300)
            
            results[f'batch_{batch_size}'] = {
                'batch_size': batch_size,
                'successful_requests': successful,
                'total_time': end_time - start_time,
                'requests_per_second': batch_size / (end_time - start_time)
            }
            
            await asyncio.sleep(5)  # 等待系统恢复
        
        return {
            'test_name': '内存使用模式测试',
            'batch_results': results
        }
    
    def generate_performance_report(self, results: List[Dict]) -> str:
        """生成性能测试报告"""
        report = []
        report.append("=" * 60)
        report.append("分布式AI平台性能测试报告")
        report.append("=" * 60)
        report.append(f"测试时间: {time.strftime('%Y-%m-%d %H:%M:%S')}")
        report.append(f"测试目标: {self.base_url}")
        report.append("")
        
        for result in results:
            report.append(f"测试项目: {result['test_name']}")
            report.append("-" * 40)
            
            if 'concurrent_users' in result:
                report.append(f"并发用户数: {result['concurrent_users']}")
                report.append(f"每用户请求数: {result['requests_per_user']}")
                report.append(f"总请求数: {result['total_requests']}")
                report.append(f"成功请求数: {result['successful_requests']}")
                report.append(f"失败请求数: {result['failed_requests']}")
                report.append(f"成功率: {result['success_rate']:.1f}%")
                
                rt = result['response_times']
                report.append(f"响应时间统计 (ms):")
                report.append(f"  最小值: {rt['min']:.1f}")
                report.append(f"  最大值: {rt['max']:.1f}")
                report.append(f"  平均值: {rt['mean']:.1f}")
                report.append(f"  中位数: {rt['median']:.1f}")
                report.append(f"  95分位: {rt['p95']:.1f}")
                report.append(f"  99分位: {rt['p99']:.1f}")
            
            elif 'duration_seconds' in result:
                report.append(f"测试持续时间: {result['duration_seconds']}秒")
                report.append(f"总请求数: {result['total_requests']}")
                report.append(f"每秒请求数: {result['requests_per_second']:.1f}")
                report.append(f"成功率: {result['success_rate']:.1f}%")
            
            elif 'batch_results' in result:
                report.append("批次测试结果:")
                for batch_name, batch_data in result['batch_results'].items():
                    report.append(f"  {batch_name}: {batch_data['requests_per_second']:.1f} RPS")
            
            report.append("")
        
        # 性能评估
        report.append("性能评估:")
        report.append("-" * 40)
        
        # 基于结果给出评估
        api_results = [r for r in results if 'response_times' in r]
        if api_results:
            avg_response_time = statistics.mean([r['response_times']['mean'] for r in api_results])
            avg_success_rate = statistics.mean([r['success_rate'] for r in api_results])
            
            if avg_response_time < 500 and avg_success_rate > 95:
                report.append("✅ 系统性能优秀")
            elif avg_response_time < 1000 and avg_success_rate > 90:
                report.append("⚠️  系统性能良好，有优化空间")
            else:
                report.append("❌ 系统性能需要优化")
            
            report.append(f"平均响应时间: {avg_response_time:.1f}ms")
            report.append(f"平均成功率: {avg_success_rate:.1f}%")
        
        report.append("")
        report.append("建议:")
        report.append("- 监控系统资源使用情况")
        report.append("- 根据负载情况调整副本数量")
        report.append("- 优化数据库查询性能")
        report.append("- 考虑启用缓存机制")
        
        return "\n".join(report)

async def main():
    parser = argparse.ArgumentParser(description='分布式AI平台性能测试')
    parser.add_argument('--url', default='http://localhost:8082', help='API基础URL')
    parser.add_argument('--token', help='认证令牌')
    parser.add_argument('--duration', type=int, default=60, help='持续负载测试时间（秒）')
    parser.add_argument('--output', default='performance_report.txt', help='报告输出文件')
    
    args = parser.parse_args()
    
    logger.info(f"开始性能测试: {args.url}")
    
    tester = PerformanceTester(args.url, args.token)
    
    try:
        # 运行各项性能测试
        results = []
        
        # API端点性能测试
        api_results = await tester.test_api_endpoints_performance()
        results.extend(api_results)
        
        # 持续负载测试
        load_result = await tester.test_sustained_load(args.duration)
        results.append(load_result)
        
        # 内存使用模式测试
        memory_result = await tester.test_memory_usage_pattern()
        results.append(memory_result)
        
        # 生成报告
        report = tester.generate_performance_report(results)
        
        # 保存报告
        with open(args.output, 'w', encoding='utf-8') as f:
            f.write(report)
        
        # 输出到控制台
        print(report)
        
        # 保存JSON格式的详细结果
        json_output = args.output.replace('.txt', '.json')
        with open(json_output, 'w', encoding='utf-8') as f:
            json.dump(results, f, indent=2, ensure_ascii=False)
        
        logger.info(f"性能测试完成，报告已保存: {args.output}")
        
    except KeyboardInterrupt:
        logger.info("性能测试被用户中断")
    except Exception as e:
        logger.error(f"性能测试异常: {e}")
        sys.exit(1)

if __name__ == "__main__":
    asyncio.run(main())