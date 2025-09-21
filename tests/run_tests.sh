#!/bin/bash

# 分布式AI平台测试运行脚本
# 自动化运行所有测试并生成报告

set -e

# 颜色定义
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m'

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

# 默认配置
BASE_URL="http://localhost:8082"
USERNAME="test_user"
password="test123"
PERFORMANCE_DURATION=60
OUTPUT_DIR="test_results"
SKIP_SETUP=false
SKIP_INTEGRATION=false
SKIP_PERFORMANCE=false

# 显示帮助信息
show_help() {
    echo "分布式AI平台测试运行脚本"
    echo ""
    echo "用法: $0 [选项]"
    echo ""
    echo "选项:"
    echo "  --url URL              API基础URL (默认: http://localhost:8082)"
    echo "  --username USER        测试用户名 (默认: test_user)"
    echo "  --password PASS         测试密码 (默认: test123)"
    echo "  --duration SECONDS     性能测试持续时间 (默认: 60)"
    echo "  --output-dir DIR       输出目录 (默认: test_results)"
    echo "  --skip-setup          跳过环境检查和设置"
    echo "  --skip-integration    跳过集成测试"
    echo "  --skip-performance    跳过性能测试"
    echo "  --help                显示帮助信息"
    echo ""
    echo "示例:"
    echo "  $0 --url http://api.example.com --duration 120"
    echo "  $0 --skip-performance --output-dir ./results"
}

# 解析命令行参数
while [[ $# -gt 0 ]]; do
    case $1 in
        --url)
            BASE_URL="$2"
            shift 2
            ;;
        --username)
            USERNAME="$2"
            shift 2
            ;;
        --password)
            password="$2"
            shift 2
            ;;
        --duration)
            PERFORMANCE_DURATION="$2"
            shift 2
            ;;
        --output-dir)
            OUTPUT_DIR="$2"
            shift 2
            ;;
        --skip-setup)
            SKIP_SETUP=true
            shift
            ;;
        --skip-integration)
            SKIP_INTEGRATION=true
            shift
            ;;
        --skip-performance)
            SKIP_PERFORMANCE=true
            shift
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

# 检查Python环境
check_python_environment() {
    log_info "检查Python环境..."
    
    if ! command -v python3 &> /dev/null; then
        log_error "Python3 未安装"
        exit 1
    fi
    
    # 检查必需的Python包
    required_packages=("requests" "aiohttp" "websockets")
    missing_packages=()
    
    for package in "${required_packages[@]}"; do
        if ! python3 -c "import $package" &> /dev/null; then
            missing_packages+=("$package")
        fi
    done
    
    if [ ${#missing_packages[@]} -gt 0 ]; then
        log_warning "缺少Python包: ${missing_packages[*]}"
        log_info "正在安装缺少的包..."
        pip3 install "${missing_packages[@]}"
    fi
    
    log_success "Python环境检查完成"
}

# 检查服务可用性
check_service_availability() {
    log_info "检查服务可用性..."
    
    # 检查基础URL是否可访问
    if curl -f -s --max-time 10 "$BASE_URL/health" > /dev/null; then
        log_success "服务可访问: $BASE_URL"
    else
        log_error "服务不可访问: $BASE_URL"
        log_info "请确保服务已启动并且URL正确"
        exit 1
    fi
}

# 创建输出目录
setup_output_directory() {
    log_info "设置输出目录..."
    
    # 创建带时间戳的输出目录
    TIMESTAMP=$(date +"%Y%m%d_%H%M%S")
    OUTPUT_DIR="${OUTPUT_DIR}_${TIMESTAMP}"
    
    mkdir -p "$OUTPUT_DIR"
    log_success "输出目录创建: $OUTPUT_DIR"
}

# 运行集成测试
run_integration_tests() {
    if [ "$SKIP_INTEGRATION" = true ]; then
        log_warning "跳过集成测试"
        return 0
    fi
    
    log_info "开始运行集成测试..."
    
    cd "$(dirname "$0")"
    
    # 运行集成测试
    if python3 integration_test.py "$BASE_URL" "$USERNAME" "$password"; then
        log_success "集成测试完成"
        
        # 移动测试报告到输出目录
        if ls test_report_*.json 1> /dev/null 2>&1; then
            mv test_report_*.json "../$OUTPUT_DIR/"
        fi
        
        return 0
    else
        log_error "集成测试失败"
        return 1
    fi
}

# 运行性能测试
run_performance_tests() {
    if [ "$SKIP_PERFORMANCE" = true ]; then
        log_warning "跳过性能测试"
        return 0
    fi
    
    log_info "开始运行性能测试..."
    
    cd "$(dirname "$0")"
    
    # 运行性能测试
    if python3 performance_test.py \
        --url "$BASE_URL" \
        --duration "$PERFORMANCE_DURATION" \
        --output "../$OUTPUT_DIR/performance_report.txt"; then
        
        log_success "性能测试完成"
        
        # 移动JSON报告
        if [ -f "performance_report.json" ]; then
            mv performance_report.json "../$OUTPUT_DIR/"
        fi
        
        return 0
    else
        log_error "性能测试失败"
        return 1
    fi
}

# 生成测试摘要报告
generate_summary_report() {
    log_info "生成测试摘要报告..."
    
    SUMMARY_FILE="$OUTPUT_DIR/test_summary.md"
    
    cat > "$SUMMARY_FILE" << EOF
# 分布式AI平台测试报告摘要

## 测试信息
- **测试时间**: $(date)
- **测试目标**: $BASE_URL
- **测试用户**: $USERNAME
- **性能测试持续时间**: ${PERFORMANCE_DURATION}秒

## 测试结果

EOF
    
    # 添加集成测试结果
    if [ "$SKIP_INTEGRATION" != true ]; then
        echo "### 集成测试" >> "$SUMMARY_FILE"
        
        if ls "$OUTPUT_DIR"/test_report_*.json 1> /dev/null 2>&1; then
            INTEGRATION_REPORT=$(ls "$OUTPUT_DIR"/test_report_*.json | head -1)
            
            # 解析JSON报告
            TOTAL_TESTS=$(python3 -c "import json; data=json.load(open('$INTEGRATION_REPORT')); print(data['total_tests'])")
            PASSED_TESTS=$(python3 -c "import json; data=json.load(open('$INTEGRATION_REPORT')); print(data['passed_tests'])")
            SUCCESS_RATE=$(python3 -c "import json; data=json.load(open('$INTEGRATION_REPORT')); print(f\"{data['success_rate']:.1f}\")")
            
            echo "- **总测试数**: $TOTAL_TESTS" >> "$SUMMARY_FILE"
            echo "- **通过测试数**: $PASSED_TESTS" >> "$SUMMARY_FILE"
            echo "- **成功率**: ${SUCCESS_RATE}%" >> "$SUMMARY_FILE"
            
            if [ "$SUCCESS_RATE" = "100.0" ]; then
                echo "- **状态**: ✅ 全部通过" >> "$SUMMARY_FILE"
            else
                echo "- **状态**: ⚠️ 部分失败" >> "$SUMMARY_FILE"
            fi
        else
            echo "- **状态**: ❌ 测试失败或未运行" >> "$SUMMARY_FILE"
        fi
        
        echo "" >> "$SUMMARY_FILE"
    fi
    
    # 添加性能测试结果
    if [ "$SKIP_PERFORMANCE" != true ]; then
        echo "### 性能测试" >> "$SUMMARY_FILE"
        
        if [ -f "$OUTPUT_DIR/performance_report.txt" ]; then
            # 提取关键性能指标
            if grep -q "系统性能优秀" "$OUTPUT_DIR/performance_report.txt"; then
                echo "- **性能评估**: ✅ 优秀" >> "$SUMMARY_FILE"
            elif grep -q "系统性能良好" "$OUTPUT_DIR/performance_report.txt"; then
                echo "- **性能评估**: ⚠️ 良好" >> "$SUMMARY_FILE"
            else
                echo "- **性能评估**: ❌ 需要优化" >> "$SUMMARY_FILE"
            fi
            
            # 提取平均响应时间和成功率
            if grep -q "平均响应时间:" "$OUTPUT_DIR/performance_report.txt"; then
                AVG_RESPONSE=$(grep "平均响应时间:" "$OUTPUT_DIR/performance_report.txt" | cut -d: -f2 | tr -d ' ')
                echo "- **平均响应时间**: $AVG_RESPONSE" >> "$SUMMARY_FILE"
            fi
            
            if grep -q "平均成功率:" "$OUTPUT_DIR/performance_report.txt"; then
                AVG_SUCCESS=$(grep "平均成功率:" "$OUTPUT_DIR/performance_report.txt" | cut -d: -f2 | tr -d ' ')
                echo "- **平均成功率**: $AVG_SUCCESS" >> "$SUMMARY_FILE"
            fi
        else
            echo "- **状态**: ❌ 测试失败或未运行" >> "$SUMMARY_FILE"
        fi
        
        echo "" >> "$SUMMARY_FILE"
    fi
    
    # 添加文件列表
    echo "## 测试文件" >> "$SUMMARY_FILE"
    echo "" >> "$SUMMARY_FILE"
    
    for file in "$OUTPUT_DIR"/*; do
        if [ -f "$file" ]; then
            filename=$(basename "$file")
            echo "- [$filename](./$filename)" >> "$SUMMARY_FILE"
        fi
    done
    
    log_success "测试摘要报告生成: $SUMMARY_FILE"
}

# 清理临时文件
cleanup() {
    log_info "清理临时文件..."
    
    # 清理当前目录下的临时文件
    rm -f test_report_*.json
    rm -f performance_report.txt
    rm -f performance_report.json
    
    log_success "清理完成"
}

# 主函数
main() {
    echo "========================================"
    echo "    分布式AI平台自动化测试"
    echo "========================================"
    echo ""
    
    log_info "测试配置:"
    log_info "  目标URL: $BASE_URL"
    log_info "  测试用户: $USERNAME"
    log_info "  性能测试时长: ${PERFORMANCE_DURATION}秒"
    log_info "  输出目录: $OUTPUT_DIR"
    echo ""
    
    # 环境检查和设置
    if [ "$SKIP_SETUP" != true ]; then
        check_python_environment
        check_service_availability
    fi
    
    setup_output_directory
    
    # 运行测试
    integration_success=true
    performance_success=true
    
    if ! run_integration_tests; then
        integration_success=false
    fi
    
    if ! run_performance_tests; then
        performance_success=false
    fi
    
    # 生成报告
    generate_summary_report
    
    # 清理
    cleanup
    
    # 显示结果
    echo ""
    echo "========================================"
    echo "           测试完成"
    echo "========================================"
    
    if [ "$integration_success" = true ] && [ "$performance_success" = true ]; then
        log_success "所有测试完成！"
        echo ""
        log_info "测试报告位置: $OUTPUT_DIR"
        log_info "查看摘要报告: cat $OUTPUT_DIR/test_summary.md"
        exit 0
    else
        log_error "部分测试失败"
        echo ""
        log_info "详细信息请查看: $OUTPUT_DIR"
        exit 1
    fi
}

# 捕获中断信号
trap 'log_error "测试被中断"; cleanup; exit 1' INT TERM

# 执行主函数
main "$@"