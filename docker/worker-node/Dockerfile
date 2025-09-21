FROM nvidia/cuda:11.8-runtime-ubuntu20.04

# 设置环境变量
ENV DEBIAN_FRONTEND=noninteractive
ENV PYTHONUNBUFFERED=1

# 安装系统依赖
RUN apt-get update && apt-get install -y \
    python3 \
    python3-pip \
    python3-dev \
    curl \
    wget \
    git \
    build-essential \
    docker.io \
    containerd \
    && rm -rf /var/lib/apt/lists/*

# 创建符号链接
RUN ln -s /usr/bin/python3 /usr/bin/python

# 设置工作目录
WORKDIR /app

# 复制requirements文件
COPY requirements.txt .

# 安装Python依赖
RUN pip3 install --no-cache-dir -r requirements.txt

# 安装PyTorch和相关AI框架
RUN pip3 install torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu118
RUN pip3 install transformers diffusers accelerate

# 复制应用代码
COPY worker-node/ ./worker-node/
COPY network/ ./network/
COPY monitoring/ ./monitoring/
COPY common/ ./common/

# 设置Python路径
ENV PYTHONPATH=/app

# 创建必要的目录
RUN mkdir -p /app/models /app/cache /app/logs

# 创建非root用户（但需要docker权限）
RUN useradd -m -u 1000 -G docker appuser && chown -R appuser:appuser /app
USER appuser

# 暴露端口
EXPOSE 8081

# 健康检查
HEALTHCHECK --interval=30s --timeout=10s --start-period=30s --retries=3 \
    CMD curl -f http://localhost:8081/health || exit 1

# 启动命令
CMD ["python", "-m", "worker-node.agent.worker_agent"]