<!--
 * @Author: lucklidi@126.com
 * @Date: 2025-09-21 09:53:45
 * @LastEditTime: 2025-09-21 10:32:37
 * @LastEditors: lucklidi@126.com
 * @Description: 
 * Copyright (c) 2025 by lucklidi, All Rights Reserved. 
-->
# 基于K8s的分布式AI服务部署方案

## 项目概述

本项目实现了一个基于Kubernetes的分布式AI服务平台，融合了边缘计算、P2P网络和自愈监控等先进技术，旨在构建高可用、低成本、易扩展的AI服务基础设施。

### 核心特性

- 🚀 **分布式架构**: 基于K8s的微服务架构，支持水平扩展
- 🔒 **多层安全**: 类洋葱网络的三层加密通信机制
- 🌐 **P2P网络**: 类迅雷网络的资源共享和模型分发
- 🔧 **自愈监控**: 基于Prometheus的智能监控和自动恢复
- 💰 **成本优化**: 利用家庭闲置PC降低70%算力成本
- 🎯 **易于部署**: 一键部署脚本，支持多种环境

## 系统架构

```
[客户端层] → [阿里云SLB] → [控制层（K8s控制平面）]
                                ↓↑
[分布式网络层（P2P组网+加密通道）] ←→ [执行层（家庭闲置PC Worker节点）]
                                ↓↑
[监控自愈层（Prometheus+自定义控制器）]
```

### 技术栈

**后端服务**
- Python 3.9+ (FastAPI, asyncio)
- Kubernetes (K3s)
- Redis, MongoDB, RabbitMQ
- Docker/containerd

**前端界面**
- React 18 + TypeScript
- Ant Design
- Axios, React Router

**监控系统**
- Prometheus + Grafana
- AlertManager
- 自定义指标收集

**AI框架支持**
- PyTorch, TensorFlow
- Hugging Face Transformers
- Stable Diffusion, LLaMA

## 快速开始

### 前置要求

**控制层（阿里云）**
- Kubernetes集群 (K8s 1.24+)
- 3个ECS实例 (2核4GB以上)
- 负载均衡器 (SLB)
- 对象存储 (OSS)

**Worker节点（家庭PC）**
- CPU: 4核以上
- 内存: 8GB以上
- 存储: 50GB以上可用空间
- GPU: NVIDIA RTX 3060+ (可选，用于AI生图)
- 系统: Ubuntu 20.04+ 或 Windows 10/11 (WSL2)

### 部署步骤

#### 1. 克隆项目

```bash
git clone https://github.com/your-org/distributed-ai-platform.git
cd distributed-ai-platform
```

#### 2. 部署控制层

```bash
# 设置执行权限
chmod +x scripts/deploy.sh

# 部署到Kubernetes集群
./scripts/deploy.sh --registry your-registry.com
```

#### 3. 接入Worker节点

在家庭PC上运行：

```bash
# 下载Worker接入脚本
curl -O https://your-domain.com/setup-worker.sh
chmod +x setup-worker.sh

# 接入集群
./setup-worker.sh \
  --control-plane-url http://your-control-plane.com:8080 \
  --token your-node-token
```

#### 4. 访问服务

- **Web界面**: http://distributed-ai.example.com
- **API文档**: http://distributed-ai.example.com/api/docs
- **监控面板**: http://grafana.distributed-ai.com

## 详细文档

### 部署指南
- [控制层部署](docs/deployment/control-plane.md)
- [Worker节点接入](docs/deployment/worker-setup.md)
- [监控系统配置](docs/deployment/monitoring.md)

### 开发文档
- [API接口文档](docs/api/README.md)
- [架构设计文档](docs/architecture/README.md)
- [开发环境搭建](docs/development/setup.md)

### 运维指南
- [系统监控](docs/operations/monitoring.md)
- [故障排查](docs/operations/troubleshooting.md)
- [性能优化](docs/operations/performance.md)

## 项目结构

```
distributed-ai-platform/
├── control-plane/          # 控制层服务
│   ├── api/               # API服务器
│   ├── scheduler/         # 任务调度器
│   └── controller/        # 控制器组件
├── worker-node/           # Worker节点
│   ├── agent/            # 节点代理
│   ├── runtime/          # 容器运行时
│   └── models/           # 模型管理
├── network/              # 网络层
│   ├── p2p/             # P2P网络
│   ├── security/        # 安全管理
│   └── discovery/       # 节点发现
├── monitoring/           # 监控系统
│   ├── prometheus/      # 指标收集
│   └── alerting/        # 告警管理
├── client/              # 客户端
│   ├── api/            # 客户端API
│   └── web/            # Web前端
├── docker/             # Docker镜像
├── k8s/               # Kubernetes配置
├── scripts/           # 部署脚本
└── docs/             # 文档
```

## 使用示例

### AI图像生成

```python
import requests

# 提交生图任务
response = requests.post('http://api.example.com/tasks/submit', json={
    'task_type': 'image_generation',
    'prompt': '一只赛博朋克风格的猫',
    'model_name': 'stable-diffusion-xl',
    'parameters': {
        'width': 1024,
        'height': 1024,
        'steps': 20
    }
})

task_id = response.json()['task_id']

# 查询任务状态
status = requests.get(f'http://api.example.com/tasks/{task_id}')
print(status.json())
```

### AI聊天对话

```python
# 提交聊天任务
response = requests.post('http://api.example.com/tasks/submit', json={
    'task_type': 'chat',
    'prompt': '请解释什么是分布式计算',
    'model_name': 'llama-3-8b',
    'parameters': {
        'max_tokens': 500,
        'temperature': 0.7
    }
})
```

## 监控指标

系统提供丰富的监控指标：

- **集群指标**: 节点数量、任务成功率、响应时间
- **节点指标**: CPU/内存/GPU使用率、网络延迟
- **任务指标**: 执行时间、失败率、队列长度
- **网络指标**: P2P连通性、数据传输速率

## 性能基准

基于测试环境的性能数据：

| 指标 | 数值 |
|------|------|
| 图像生成 (1024x1024) | 15-30秒 |
| 文本生成 (500 tokens) | 5-10秒 |
| 并发任务处理 | 100+ |
| 节点故障恢复时间 | <30秒 |
| 模型分发速度 | 50MB/s+ |

## 贡献指南

我们欢迎社区贡献！请阅读 [CONTRIBUTING.md](CONTRIBUTING.md) 了解详细信息。

### 开发流程

1. Fork 项目
2. 创建特性分支 (`git checkout -b feature/amazing-feature`)
3. 提交更改 (`git commit -m 'Add amazing feature'`)
4. 推送分支 (`git push origin feature/amazing-feature`)
5. 创建 Pull Request

## 许可证

本项目采用 MIT 许可证 - 查看 [LICENSE](LICENSE) 文件了解详情。

## 支持与反馈

- **问题报告**: [GitHub Issues](https://github.com/your-org/distributed-ai-platform/issues)
- **功能请求**: [GitHub Discussions](https://github.com/your-org/distributed-ai-platform/discussions)
- **技术支持**: support@distributed-ai.com
- **社区交流**: [Discord](https://discord.gg/distributed-ai)

## 致谢

感谢以下开源项目的支持：

- [Kubernetes](https://kubernetes.io/)
- [FastAPI](https://fastapi.tiangolo.com/)
- [React](https://reactjs.org/)
- [Prometheus](https://prometheus.io/)
- [Ant Design](https://ant.design/)

---

**注意**: 本项目仅供学习和研究使用，生产环境部署请确保遵循相关法律法规和安全最佳实践。