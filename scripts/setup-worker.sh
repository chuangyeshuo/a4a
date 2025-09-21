#!/bin/bash

# Worker节点接入脚本
# 用于家庭PC接入分布式AI集群

set -e

# 颜色定义
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m'

# 配置变量
CONTROL_PLANE_URL=""
NODE_TOKEN=""
NODE_NAME=""
INSTALL_DIR="/opt/distributed-ai"
SERVICE_NAME="distributed-ai-worker"

# 日志函数
log_info() {
    echo -e "${BLUE}[INFO]${NC} $1"
}

log_success() {
    echo -e "${GREEN}[SUCCESS]${NC} $1"
}

log_warning() {
    echo -e "${YELLOW}[WARNING]${NC} $1"
}

log_error() {
    echo -e "${RED}[ERROR]${NC} $1"
}

# 显示帮助信息
show_help() {
    echo "Worker节点接入脚本"
    echo ""
    echo "用法: $0 --control-plane-url <URL> --token <TOKEN> [选项]"
    echo ""
    echo "必需参数:"
    echo "  --control-plane-url URL  控制层API地址"
    echo "  --token TOKEN           节点接入令牌"
    echo ""
    echo "可选参数:"
    echo "  --node-name NAME        节点名称（默认：自动生成）"
    echo "  --install-dir DIR       安装目录（默认：/opt/distributed-ai）"
    echo "  --uninstall            卸载Worker节点"
    echo "  --help                 显示帮助信息"
    echo ""
    echo "示例:"
    echo "  $0 --control-plane-url http://control.example.com:8080 --token abc123"
}

# 检查系统要求
check_system_requirements() {
    log_info "检查系统要求..."
    
    # 检查操作系统
    if [[ "$OSTYPE" == "linux-gnu"* ]]; then
        OS="linux"
    elif [[ "$OSTYPE" == "darwin"* ]]; then
        OS="macos"
        log_error "暂不支持macOS，请使用Linux系统"
        exit 1
    elif [[ "$OSTYPE" == "msys" ]] || [[ "$OSTYPE" == "cygwin" ]]; then
        OS="windows"
        log_error "请在WSL2环境中运行此脚本"
        exit 1
    else
        log_error "不支持的操作系统: $OSTYPE"
        exit 1
    fi
    
    # 检查CPU核心数
    CPU_CORES=$(nproc)
    if [ "$CPU_CORES" -lt 4 ]; then
        log_warning "CPU核心数少于4核，可能影响性能"
    fi
    
    # 检查内存
    MEMORY_GB=$(free -g | awk '/^Mem:/{print $2}')
    if [ "$MEMORY_GB" -lt 8 ]; then
        log_warning "内存少于8GB，可能影响AI任务执行"
    fi
    
    # 检查磁盘空间
    DISK_SPACE=$(df / | awk 'NR==2{print $4}')
    DISK_SPACE_GB=$((DISK_SPACE / 1024 / 1024))
    if [ "$DISK_SPACE_GB" -lt 50 ]; then
        log_warning "可用磁盘空间少于50GB，可能影响模型存储"
    fi
    
    # 检查GPU（可选）
    if command -v nvidia-smi &> /dev/null; then
        GPU_INFO=$(nvidia-smi --query-gpu=name,memory.total --format=csv,noheader,nounits)
        log_info "检测到GPU: $GPU_INFO"
        HAS_GPU=true
    else
        log_info "未检测到NVIDIA GPU，将使用CPU模式"
        HAS_GPU=false
    fi
    
    log_success "系统要求检查完成"
}

# 安装依赖
install_dependencies() {
    log_info "安装系统依赖..."
    
    # 更新包管理器
    if command -v apt-get &> /dev/null; then
        sudo apt-get update
        sudo apt-get install -y curl wget git python3 python3-pip docker.io
    elif command -v yum &> /dev/null; then
        sudo yum update -y
        sudo yum install -y curl wget git python3 python3-pip docker
    elif command -v dnf &> /dev/null; then
        sudo dnf update -y
        sudo dnf install -y curl wget git python3 python3-pip docker
    else
        log_error "不支持的包管理器"
        exit 1
    fi
    
    # 启动Docker服务
    sudo systemctl enable docker
    sudo systemctl start docker
    
    # 将当前用户添加到docker组
    sudo usermod -aG docker $USER
    
    # 安装Python依赖
    pip3 install --user docker kubernetes redis pika requests cryptography
    
    log_success "依赖安装完成"
}

# 下载Worker节点程序
download_worker() {
    log_info "下载Worker节点程序..."
    
    # 创建安装目录
    sudo mkdir -p "$INSTALL_DIR"
    sudo chown $USER:$USER "$INSTALL_DIR"
    
    # 下载Worker节点镜像
    docker pull distributed-ai/worker-node:latest
    
    # 创建配置文件
    cat > "$INSTALL_DIR/worker-config.yaml" << EOF
server:
  host: "0.0.0.0"
  port: 8081

control_plane:
  api_url: "$CONTROL_PLANE_URL"
  heartbeat_interval: 30
  token: "$NODE_TOKEN"

node:
  name: "$NODE_NAME"
  region: "$(curl -s ipinfo.io/region || echo 'unknown')"
  has_gpu: $HAS_GPU

runtime:
  container_runtime: "docker"
  max_concurrent_tasks: 3
  model_cache_size: "10GB"

p2p:
  enable: true
  port: 9001
  bootstrap_nodes: []

monitoring:
  metrics_port: 9091
  
logging:
  level: "INFO"
  file: "$INSTALL_DIR/logs/worker.log"
EOF
    
    log_success "Worker节点程序下载完成"
}

# 创建系统服务
create_service() {
    log_info "创建系统服务..."
    
    # 创建systemd服务文件
    sudo tee /etc/systemd/system/$SERVICE_NAME.service > /dev/null << EOF
[Unit]
Description=Distributed AI Worker Node
After=docker.service
Requires=docker.service

[Service]
Type=simple
User=$USER
WorkingDirectory=$INSTALL_DIR
ExecStartPre=-/usr/bin/docker stop distributed-ai-worker
ExecStartPre=-/usr/bin/docker rm distributed-ai-worker
ExecStart=/usr/bin/docker run --rm --name distributed-ai-worker \\
    --network host \\
    --privileged \\
    -v /var/run/docker.sock:/var/run/docker.sock \\
    -v $INSTALL_DIR:/app/config \\
    -v $INSTALL_DIR/models:/app/models \\
    -v $INSTALL_DIR/cache:/app/cache \\
    -v $INSTALL_DIR/logs:/app/logs \\
    $([ "$HAS_GPU" = true ] && echo "--gpus all") \\
    -e CONFIG_PATH=/app/config/worker-config.yaml \\
    distributed-ai/worker-node:latest
ExecStop=/usr/bin/docker stop distributed-ai-worker
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
EOF
    
    # 重新加载systemd配置
    sudo systemctl daemon-reload
    
    # 启用服务
    sudo systemctl enable $SERVICE_NAME
    
    log_success "系统服务创建完成"
}

# 注册节点
register_node() {
    log_info "向控制层注册节点..."
    
    # 准备节点信息
    NODE_INFO=$(cat << EOF
{
    "node_name": "$NODE_NAME",
    "node_token": "$NODE_TOKEN",
    "hardware_info": {
        "cpu_cores": $CPU_CORES,
        "memory_gb": $MEMORY_GB,
        "disk_gb": $DISK_SPACE_GB,
        "has_gpu": $HAS_GPU,
        "gpu_info": "$(nvidia-smi --query-gpu=name --format=csv,noheader || echo 'N/A')"
    },
    "network_info": {
        "ip_address": "$(curl -s ipinfo.io/ip || echo 'unknown')",
        "region": "$(curl -s ipinfo.io/region || echo 'unknown')"
    }
}
EOF
)
    
    # 发送注册请求
    RESPONSE=$(curl -s -X POST "$CONTROL_PLANE_URL/api/nodes/register" \
        -H "Content-Type: application/json" \
        -H "Authorization: Bearer $NODE_TOKEN" \
        -d "$NODE_INFO")
    
    if echo "$RESPONSE" | grep -q "success"; then
        log_success "节点注册成功"
    else
        log_error "节点注册失败: $RESPONSE"
        exit 1
    fi
}

# 启动Worker服务
start_worker() {
    log_info "启动Worker节点服务..."
    
    # 创建必要的目录
    mkdir -p "$INSTALL_DIR/models" "$INSTALL_DIR/cache" "$INSTALL_DIR/logs"
    
    # 启动服务
    sudo systemctl start $SERVICE_NAME
    
    # 检查服务状态
    sleep 5
    if sudo systemctl is-active --quiet $SERVICE_NAME; then
        log_success "Worker节点服务启动成功"
    else
        log_error "Worker节点服务启动失败"
        sudo systemctl status $SERVICE_NAME
        exit 1
    fi
}

# 卸载Worker节点
uninstall_worker() {
    log_warning "开始卸载Worker节点..."
    
    # 停止服务
    sudo systemctl stop $SERVICE_NAME || true
    sudo systemctl disable $SERVICE_NAME || true
    
    # 删除服务文件
    sudo rm -f /etc/systemd/system/$SERVICE_NAME.service
    sudo systemctl daemon-reload
    
    # 删除Docker容器和镜像
    docker stop distributed-ai-worker || true
    docker rm distributed-ai-worker || true
    docker rmi distributed-ai/worker-node:latest || true
    
    # 删除安装目录
    sudo rm -rf "$INSTALL_DIR"
    
    log_success "Worker节点卸载完成"
}

# 显示状态信息
show_status() {
    echo ""
    echo "=== Worker节点状态 ==="
    echo "节点名称: $NODE_NAME"
    echo "安装目录: $INSTALL_DIR"
    echo "服务状态: $(sudo systemctl is-active $SERVICE_NAME)"
    echo ""
    echo "=== 管理命令 ==="
    echo "查看服务状态: sudo systemctl status $SERVICE_NAME"
    echo "查看日志: sudo journalctl -u $SERVICE_NAME -f"
    echo "重启服务: sudo systemctl restart $SERVICE_NAME"
    echo "停止服务: sudo systemctl stop $SERVICE_NAME"
    echo ""
    echo "=== 配置文件 ==="
    echo "Worker配置: $INSTALL_DIR/worker-config.yaml"
    echo "日志文件: $INSTALL_DIR/logs/worker.log"
    echo ""
}

# 主函数
main() {
    echo "========================================"
    echo "    分布式AI Worker节点接入脚本"
    echo "========================================"
    echo ""
    
    # 解析命令行参数
    while [[ $# -gt 0 ]]; do
        case $1 in
            --control-plane-url)
                CONTROL_PLANE_URL="$2"
                shift 2
                ;;
            --token)
                NODE_TOKEN="$2"
                shift 2
                ;;
            --node-name)
                NODE_NAME="$2"
                shift 2
                ;;
            --install-dir)
                INSTALL_DIR="$2"
                shift 2
                ;;
            --uninstall)
                uninstall_worker
                exit 0
                ;;
            --help)
                show_help
                exit 0
                ;;
            *)
                log_error "未知参数: $1"
                show_help
                exit 1
                ;;
        esac
    done
    
    # 检查必需参数
    if [ -z "$CONTROL_PLANE_URL" ] || [ -z "$NODE_TOKEN" ]; then
        log_error "缺少必需参数"
        show_help
        exit 1
    fi
    
    # 生成默认节点名称
    if [ -z "$NODE_NAME" ]; then
        NODE_NAME="worker-$(hostname)-$(date +%s)"
    fi
    
    # 检查是否以root权限运行
    if [ "$EUID" -eq 0 ]; then
        log_error "请不要以root权限运行此脚本"
        exit 1
    fi
    
    # 执行安装流程
    check_system_requirements
    install_dependencies
    download_worker
    create_service
    register_node
    start_worker
    show_status
    
    log_success "Worker节点接入完成！"
}

# 捕获中断信号
trap 'log_error "安装被中断"; exit 1' INT TERM

# 执行主函数
main "$@"