# API接口文档

## 概述

分布式AI平台提供RESTful API接口，支持任务提交、状态查询、结果获取等功能。所有API都需要JWT认证。

## 基础信息

- **Base URL**: `http://distributed-ai.example.com/api`
- **认证方式**: Bearer Token (JWT)
- **数据格式**: JSON
- **字符编码**: UTF-8

## 认证

### 获取访问令牌

```http
POST /auth/login
Content-Type: application/json

{
  "username": "your_username",
  "password": "your_password"
}
```

**响应示例**:
```json
{
  "access_token": "eyJ0eXAiOiJKV1QiLCJhbGciOiJIUzI1NiJ9...",
  "token_type": "bearer",
  "expires_in": 86400,
  "user_info": {
    "user_id": "123",
    "username": "your_username",
    "role": "user"
  }
}
```

### 使用访问令牌

在所有API请求的Header中包含：
```http
Authorization: Bearer your_access_token
```

## 任务管理API

### 提交任务

创建新的AI任务。

```http
POST /tasks/submit
Content-Type: application/json
Authorization: Bearer {token}

{
  "task_type": "image_generation",
  "prompt": "一只赛博朋克风格的猫",
  "model_name": "stable-diffusion-xl",
  "parameters": {
    "width": 1024,
    "height": 1024,
    "steps": 20,
    "guidance_scale": 7.5
  },
  "priority": 1
}
```

**参数说明**:
- `task_type`: 任务类型 (`image_generation`, `chat`, `text_generation`)
- `prompt`: 提示词
- `model_name`: 模型名称
- `parameters`: 模型参数（可选）
- `priority`: 优先级 (1-3，数字越大优先级越高)

**响应示例**:
```json
{
  "task_id": "task_123456789",
  "status": "pending",
  "created_at": "2024-01-01T12:00:00Z",
  "estimated_time": 30,
  "message": "任务已提交，正在排队处理"
}
```

### 查询任务状态

```http
GET /tasks/{task_id}
Authorization: Bearer {token}
```

**响应示例**:
```json
{
  "task_id": "task_123456789",
  "status": "running",
  "progress": 65,
  "created_at": "2024-01-01T12:00:00Z",
  "started_at": "2024-01-01T12:01:00Z",
  "estimated_completion": "2024-01-01T12:02:30Z",
  "assigned_node": "worker-node-001",
  "message": "正在生成图像..."
}
```

**状态说明**:
- `pending`: 等待处理
- `running`: 正在执行
- `completed`: 已完成
- `failed`: 执行失败
- `cancelled`: 已取消

### 获取任务结果

```http
GET /tasks/{task_id}/result
Authorization: Bearer {token}
```

**图像生成任务响应**:
```http
Content-Type: image/png
Content-Length: 1234567

[二进制图像数据]
```

**文本生成任务响应**:
```json
{
  "result": "分布式计算是一种计算模式...",
  "type": "text",
  "metadata": {
    "tokens_generated": 150,
    "processing_time": 5.2
  }
}
```

### 取消任务

```http
DELETE /tasks/{task_id}
Authorization: Bearer {token}
```

**响应示例**:
```json
{
  "message": "任务已取消",
  "task_id": "task_123456789",
  "status": "cancelled"
}
```

### 获取用户任务列表

```http
GET /tasks?status=completed&limit=20&offset=0
Authorization: Bearer {token}
```

**查询参数**:
- `status`: 任务状态过滤（可选）
- `limit`: 返回数量限制（默认20）
- `offset`: 偏移量（默认0）

**响应示例**:
```json
{
  "tasks": [
    {
      "task_id": "task_123456789",
      "task_type": "image_generation",
      "status": "completed",
      "created_at": "2024-01-01T12:00:00Z",
      "completed_at": "2024-01-01T12:02:30Z",
      "prompt": "一只赛博朋克风格的猫"
    }
  ],
  "total": 100,
  "limit": 20,
  "offset": 0
}
```

## 系统状态API

### 获取系统状态

```http
GET /system/status
Authorization: Bearer {token}
```

**响应示例**:
```json
{
  "total_nodes": 15,
  "online_nodes": 12,
  "total_tasks": 1000,
  "running_tasks": 8,
  "completed_tasks": 950,
  "failed_tasks": 42,
  "average_response_time": 25.5,
  "system_health": "healthy",
  "last_updated": "2024-01-01T12:00:00Z"
}
```

### 获取可用模型

```http
GET /models
Authorization: Bearer {token}
```

**响应示例**:
```json
{
  "models": [
    {
      "model_id": "stable-diffusion-xl",
      "name": "Stable Diffusion XL",
      "type": "image_generation",
      "description": "高质量图像生成模型",
      "parameters": {
        "max_width": 1024,
        "max_height": 1024,
        "supported_formats": ["png", "jpg"]
      },
      "available_nodes": 8
    },
    {
      "model_id": "llama-3-8b",
      "name": "LLaMA 3 8B",
      "type": "text_generation",
      "description": "大型语言模型",
      "parameters": {
        "max_tokens": 4096,
        "context_length": 8192
      },
      "available_nodes": 5
    }
  ]
}
```

## 文件上传API

### 上传文件

```http
POST /upload
Content-Type: multipart/form-data
Authorization: Bearer {token}

file: [文件数据]
```

**响应示例**:
```json
{
  "file_id": "file_123456789",
  "filename": "input_image.jpg",
  "size": 1024000,
  "content_type": "image/jpeg",
  "upload_time": "2024-01-01T12:00:00Z",
  "url": "/files/file_123456789"
}
```

## 错误处理

### 错误响应格式

```json
{
  "error": {
    "code": "INVALID_REQUEST",
    "message": "请求参数无效",
    "details": "prompt字段不能为空"
  },
  "request_id": "req_123456789",
  "timestamp": "2024-01-01T12:00:00Z"
}
```

### 常见错误码

| 错误码 | HTTP状态码 | 描述 |
|--------|------------|------|
| `UNAUTHORIZED` | 401 | 未授权访问 |
| `FORBIDDEN` | 403 | 权限不足 |
| `INVALID_REQUEST` | 400 | 请求参数无效 |
| `RESOURCE_NOT_FOUND` | 404 | 资源不存在 |
| `RATE_LIMIT_EXCEEDED` | 429 | 请求频率超限 |
| `INTERNAL_ERROR` | 500 | 服务器内部错误 |
| `SERVICE_UNAVAILABLE` | 503 | 服务暂不可用 |

## 限制说明

### 请求频率限制

- **普通用户**: 100请求/分钟
- **高级用户**: 500请求/分钟
- **企业用户**: 2000请求/分钟

### 文件大小限制

- **图像文件**: 最大100MB
- **文本文件**: 最大10MB
- **其他文件**: 最大50MB

### 任务限制

- **并发任务**: 普通用户最多3个，高级用户最多10个
- **任务超时**: 图像生成300秒，文本生成120秒
- **结果保存**: 完成后保存7天

## SDK示例

### Python SDK

```python
import requests
import json

class DistributedAIClient:
    def __init__(self, base_url, token):
        self.base_url = base_url
        self.headers = {
            'Authorization': f'Bearer {token}',
            'Content-Type': 'application/json'
        }
    
    def submit_task(self, task_type, prompt, model_name, **kwargs):
        data = {
            'task_type': task_type,
            'prompt': prompt,
            'model_name': model_name,
            'parameters': kwargs
        }
        response = requests.post(
            f'{self.base_url}/tasks/submit',
            headers=self.headers,
            json=data
        )
        return response.json()
    
    def get_task_status(self, task_id):
        response = requests.get(
            f'{self.base_url}/tasks/{task_id}',
            headers=self.headers
        )
        return response.json()
    
    def get_task_result(self, task_id):
        response = requests.get(
            f'{self.base_url}/tasks/{task_id}/result',
            headers=self.headers
        )
        return response

# 使用示例
client = DistributedAIClient('http://api.example.com', 'your_token')

# 提交图像生成任务
task = client.submit_task(
    task_type='image_generation',
    prompt='一只赛博朋克风格的猫',
    model_name='stable-diffusion-xl',
    width=1024,
    height=1024
)

print(f"任务ID: {task['task_id']}")

# 查询任务状态
status = client.get_task_status(task['task_id'])
print(f"任务状态: {status['status']}")

# 获取结果（任务完成后）
if status['status'] == 'completed':
    result = client.get_task_result(task['task_id'])
    with open('result.png', 'wb') as f:
        f.write(result.content)
```

### JavaScript SDK

```javascript
class DistributedAIClient {
    constructor(baseUrl, token) {
        this.baseUrl = baseUrl;
        this.headers = {
            'Authorization': `Bearer ${token}`,
            'Content-Type': 'application/json'
        };
    }

    async submitTask(taskType, prompt, modelName, parameters = {}) {
        const response = await fetch(`${this.baseUrl}/tasks/submit`, {
            method: 'POST',
            headers: this.headers,
            body: JSON.stringify({
                task_type: taskType,
                prompt: prompt,
                model_name: modelName,
                parameters: parameters
            })
        });
        return await response.json();
    }

    async getTaskStatus(taskId) {
        const response = await fetch(`${this.baseUrl}/tasks/${taskId}`, {
            headers: this.headers
        });
        return await response.json();
    }

    async getTaskResult(taskId) {
        const response = await fetch(`${this.baseUrl}/tasks/${taskId}/result`, {
            headers: this.headers
        });
        return response;
    }
}

// 使用示例
const client = new DistributedAIClient('http://api.example.com', 'your_token');

// 提交任务
const task = await client.submitTask(
    'image_generation',
    '一只赛博朋克风格的猫',
    'stable-diffusion-xl',
    { width: 1024, height: 1024 }
);

console.log(`任务ID: ${task.task_id}`);
```

## 更新日志

### v1.0.0 (2024-01-01)
- 初始版本发布
- 支持图像生成和文本生成任务
- 基础的任务管理功能

### v1.1.0 (计划中)
- 支持批量任务提交
- 增加任务优先级调整
- 支持实时任务进度推送

---

如有疑问，请联系技术支持：api-support@distributed-ai.com