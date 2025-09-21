#!/bin/bash

# 基于K8s的分布式AI服务部署脚本
# 作者: 分布式部署专家
# 版本: 1.0.0

set -e

# 颜色定义
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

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

# 检查依赖
check_dependencies() {
    log_info "检查部署依赖..."
    
    # 检查kubectl
    if ! command -v kubectl &> /dev/null; then
        log_error "kubectl 未安装，请先安装 kubectl"
        exit 1
    fi
    
    # 检查docker
    if ! command -v docker &> /dev/null; then
        log_error "Docker 未安装，请先安装 Docker"
        exit 1
    fi
    
    # 检查helm（可选）
    if ! command -v helm &> /dev/null; then
        log_warning "Helm 未安装，将跳过 Helm 相关功能"
    fi
    
    # 检查集群连接
    if ! kubectl cluster-info &> /dev/null; then
        log_error "无法连接到 Kubernetes 集群，请检查 kubeconfig"
        exit 1
    fi
    
    log_success "依赖检查完成"
}

# 构建Docker镜像
build_images() {
    log_info "构建Docker镜像..."
    
    local images=(
        "control-plane:docker/control-plane"
        "worker-node:docker/worker-node"
        "client-api:docker/client-api"
        "client-web:docker/client-web"
    )
    
    for image_info in "${images[@]}"; do
        IFS=':' read -r image_name dockerfile_path <<< "$image_info"
        
        log_info "构建镜像: distributed-ai/$image_name"
        docker build -t "distributed-ai/$image_name:latest" -f "$dockerfile_path/Dockerfile" .
        
        if [ $? -eq 0 ]; then
            log_success "镜像构建成功: distributed-ai/$image_name"
        else
            log_error "镜像构建失败: distributed-ai/$image_name"
            exit 1
        fi
    done
}

# 推送镜像到仓库（可选）
push_images() {
    if [ "$PUSH_IMAGES" = "true" ]; then
        log_info "推送镜像到仓库..."
        
        local images=(
            "control-plane"
            "worker-node"
            "client-api"
            "client-web"
        )
        
        for image in "${images[@]}"; do
            log_info "推送镜像: $REGISTRY/distributed-ai/$image:latest"
            docker tag "distributed-ai/$image:latest" "$REGISTRY/distributed-ai/$image:latest"
            docker push "$REGISTRY/distributed-ai/$image:latest"
        done
        
        log_success "镜像推送完成"
    fi
}

# 创建命名空间
create_namespaces() {
    log_info "创建Kubernetes命名空间..."
    kubectl apply -f k8s/namespace.yaml
    log_success "命名空间创建完成"
}

# 部署基础设施服务
deploy_infrastructure() {
    log_info "部署基础设施服务..."
    
    # 部署ConfigMap
    kubectl apply -f k8s/configmap.yaml
    
    # 部署基础设施（Redis, MongoDB, RabbitMQ）
    kubectl apply -f k8s/infrastructure.yaml
    
    # 等待基础设施服务就绪
    log_info "等待基础设施服务启动..."
    kubectl wait --for=condition=available --timeout=300s deployment/redis -n distributed-ai
    kubectl wait --for=condition=available --timeout=300s deployment/mongodb -n distributed-ai
    kubectl wait --for=condition=available --timeout=300s deployment/rabbitmq -n distributed-ai
    
    log_success "基础设施服务部署完成"
}

# 部署控制层
deploy_control_plane() {
    log_info "部署控制层服务..."
    
    kubectl apply -f k8s/control-plane-deployment.yaml
    
    # 等待控制层服务就绪
    log_info "等待控制层服务启动..."
    kubectl wait --for=condition=available --timeout=300s deployment/control-plane -n distributed-ai
    
    log_success "控制层服务部署完成"
}

# 部署客户端服务
deploy_client_services() {
    log_info "部署客户端服务..."
    
    # 部署客户端API
    kubectl apply -f k8s/client-api-deployment.yaml
    
    # 部署客户端Web
    kubectl apply -f k8s/client-web-deployment.yaml
    
    # 等待客户端服务就绪
    log_info "等待客户端服务启动..."
    kubectl wait --for=condition=available --timeout=300s deployment/client-api -n distributed-ai
    kubectl wait --for=condition=available --timeout=300s deployment/client-web -n distributed-ai
    
    log_success "客户端服务部署完成"
}

# 部署监控系统
deploy_monitoring() {
    log_info "部署监控系统..."
    
    kubectl apply -f k8s/monitoring.yaml
    
    # 等待监控服务就绪
    log_info "等待监控服务启动..."
    kubectl wait --for=condition=available --timeout=300s deployment/prometheus -n distributed-ai-monitoring
    kubectl wait --for=condition=available --timeout=300s deployment/grafana -n distributed-ai-monitoring
    kubectl wait --for=condition=available --timeout=300s deployment/alertmanager -n distributed-ai-monitoring
    
    log_success "监控系统部署完成"
}

# 验证部署
verify_deployment() {
    log_info "验证部署状态..."
    
    # 检查所有Pod状态
    log_info "检查分布式AI服务Pod状态:"
    kubectl get pods -n distributed-ai
    
    log_info "检查监控服务Pod状态:"
    kubectl get pods -n distributed-ai-monitoring
    
    # 检查服务状态
    log_info "检查服务状态:"
    kubectl get svc -n distributed-ai
    kubectl get svc -n distributed-ai-monitoring
    
    # 检查Ingress状态
    log_info "检查Ingress状态:"
    kubectl get ingress -n distributed-ai
    kubectl get ingress -n distributed-ai-monitoring
    
    log_success "部署验证完成"
}

# 显示访问信息
show_access_info() {
    log_info "部署完成！访问信息如下:"
    
    echo ""
    echo "=== 服务访问地址 ==="
    echo "前端Web界面: http://distributed-ai.example.com"
    echo "客户端API: http://distributed-ai.example.com/api"
    echo ""
    echo "=== 监控系统 ==="
    echo "Prometheus: http://prometheus.distributed-ai.com"
    echo "Grafana: http://grafana.distributed-ai.com (admin/admin123)"
    echo "AlertManager: http://alertmanager.distributed-ai.com"
    echo ""
    echo "=== 管理命令 ==="
    echo "查看Pod状态: kubectl get pods -n distributed-ai"
    echo "查看日志: kubectl logs -f deployment/control-plane -n distributed-ai"
    echo "进入Pod: kubectl exec -it deployment/control-plane -n distributed-ai -- /bin/bash"
    echo ""
    
    log_success "部署完成！"
}

# 清理部署
cleanup() {
    log_warning "开始清理部署..."
    
    # 删除应用
    kubectl delete -f k8s/client-web-deployment.yaml --ignore-not-found=true
    kubectl delete -f k8s/client-api-deployment.yaml --ignore-not-found=true
    kubectl delete -f k8s/control-plane-deployment.yaml --ignore-not-found=true
    kubectl delete -f k8s/infrastructure.yaml --ignore-not-found=true
    kubectl delete -f k8s/monitoring.yaml --ignore-not-found=true
    kubectl delete -f k8s/configmap.yaml --ignore-not-found=true
    kubectl delete -f k8s/namespace.yaml --ignore-not-found=true
    
    log_success "清理完成"
}

# 主函数
main() {
    echo "========================================"
    echo "  基于K8s的分布式AI服务部署脚本"
    echo "========================================"
    echo ""
    
    # 解析命令行参数
    while [[ $# -gt 0 ]]; do
        case $1 in
            --cleanup)
                cleanup
                exit 0
                ;;
            --build-only)
                BUILD_ONLY=true
                shift
                ;;
            --push-images)
                PUSH_IMAGES=true
                shift
                ;;
            --registry)
                REGISTRY="$2"
                shift 2
                ;;
            --skip-build)
                SKIP_BUILD=true
                shift
                ;;
            --help)
                echo "用法: $0 [选项]"
                echo ""
                echo "选项:"
                echo "  --cleanup        清理所有部署的资源"
                echo "  --build-only     仅构建Docker镜像"
                echo "  --push-images    推送镜像到仓库"
                echo "  --registry URL   指定镜像仓库地址"
                echo "  --skip-build     跳过镜像构建"
                echo "  --help           显示帮助信息"
                exit 0
                ;;
            *)
                log_error "未知参数: $1"
                exit 1
                ;;
        esac
    done
    
    # 设置默认值
    REGISTRY=${REGISTRY:-"localhost:5000"}
    PUSH_IMAGES=${PUSH_IMAGES:-false}
    BUILD_ONLY=${BUILD_ONLY:-false}
    SKIP_BUILD=${SKIP_BUILD:-false}
    
    # 执行部署流程
    check_dependencies
    
    if [ "$SKIP_BUILD" != "true" ]; then
        build_images
        push_images
    fi
    
    if [ "$BUILD_ONLY" = "true" ]; then
        log_success "镜像构建完成"
        exit 0
    fi
    
    create_namespaces
    deploy_infrastructure
    deploy_control_plane
    deploy_client_services
    deploy_monitoring
    verify_deployment
    show_access_info
}

# 捕获中断信号
trap 'log_error "部署被中断"; exit 1' INT TERM

# 执行主函数
main "$@"