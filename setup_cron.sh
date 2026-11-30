#!/bin/bash

# 校园网自动登录CRON设置脚本
# 此脚本用于设置定时任务和开机自启动

set -e

# 获取脚本所在目录的绝对路径
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MAIN_SCRIPT="$SCRIPT_DIR/main.py"
PYTHON_PATH="$(which python3)"

# 颜色定义
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

# 打印带颜色的消息
print_info() {
    echo -e "${GREEN}[INFO]${NC} $1"
}

print_warning() {
    echo -e "${YELLOW}[WARNING]${NC} $1"
}

print_error() {
    echo -e "${RED}[ERROR]${NC} $1"
}

# 检查Python脚本是否存在
check_script() {
    if [ ! -f "$MAIN_SCRIPT" ]; then
        print_error "找不到主脚本文件: $MAIN_SCRIPT"
        exit 1
    fi
    
    if [ ! -f "$SCRIPT_DIR/config.py" ]; then
        print_error "找不到配置文件: $SCRIPT_DIR/config.py"
        print_warning "请先配置config.py文件中的用户名和密码"
        exit 1
    fi
    
    print_info "脚本文件检查通过"
}

# 检查配置文件
check_config() {
    if grep -q "username.*:.*''" "$SCRIPT_DIR/config.py" || grep -q "password.*:.*''" "$SCRIPT_DIR/config.py"; then
        print_warning "检测到配置文件中用户名或密码为空"
        print_warning "请编辑 $SCRIPT_DIR/config.py 文件，填写正确的用户名和密码"
        read -p "是否继续设置CRON任务？(y/N): " -n 1 -r
        echo
        if [[ ! $REPLY =~ ^[Yy]$ ]]; then
            print_info "已取消设置"
            exit 0
        fi
    fi
}

# 设置CRON任务
setup_cron() {
    print_info "开始设置CRON任务..."
    
    # 备份当前的crontab
    crontab -l > /tmp/crontab_backup_$(date +%Y%m%d_%H%M%S) 2>/dev/null || true
    
    # 获取当前的crontab内容
    CURRENT_CRON=$(crontab -l 2>/dev/null || echo "")
    
    # 检查是否已经存在相同的任务
    if echo "$CURRENT_CRON" | grep -q "$MAIN_SCRIPT"; then
        print_warning "检测到已存在的自动登录任务"
        read -p "是否要替换现有任务？(y/N): " -n 1 -r
        echo
        if [[ $REPLY =~ ^[Yy]$ ]]; then
            # 删除现有的相关任务
            CURRENT_CRON=$(echo "$CURRENT_CRON" | grep -v "$MAIN_SCRIPT")
        else
            print_info "保留现有任务，退出设置"
            return 0
        fi
    fi
    
    # 创建新的cron任务
    NEW_CRON="$CURRENT_CRON
# 校园网自动登录任务 - 每5分钟检查一次
*/5 * * * * $PYTHON_PATH $MAIN_SCRIPT >> /tmp/autologin_cron.log 2>&1

# 开机自动执行一次校园网登录
@reboot sleep 30 && $PYTHON_PATH $MAIN_SCRIPT >> /tmp/autologin_boot.log 2>&1"
    
    # 应用新的crontab
    echo "$NEW_CRON" | crontab -
    
    if [ $? -eq 0 ]; then
        print_info "CRON任务设置成功！"
        print_info "任务详情："
        print_info "  - 每5分钟自动检查并登录校园网"
        print_info "  - 开机后30秒自动执行一次登录"
        print_info "  - 日志文件: /tmp/autologin_cron.log 和 /tmp/autologin_boot.log"
    else
        print_error "CRON任务设置失败！"
        exit 1
    fi
}

# 显示当前CRON任务
show_cron() {
    print_info "当前的CRON任务："
    crontab -l 2>/dev/null || print_warning "没有找到CRON任务"
}

# 删除CRON任务
remove_cron() {
    print_info "开始删除校园网自动登录CRON任务..."
    
    CURRENT_CRON=$(crontab -l 2>/dev/null || echo "")
    
    if echo "$CURRENT_CRON" | grep -q "$MAIN_SCRIPT"; then
        # 删除相关任务
        NEW_CRON=$(echo "$CURRENT_CRON" | grep -v "$MAIN_SCRIPT" | grep -v "校园网自动登录")
        echo "$NEW_CRON" | crontab -
        print_info "CRON任务删除成功！"
    else
        print_warning "没有找到相关的CRON任务"
    fi
}

# 测试脚本
test_script() {
    print_info "开始测试校园网登录脚本..."
    
    if [ ! -x "$PYTHON_PATH" ]; then
        print_error "Python3未找到或不可执行"
        exit 1
    fi
    
    print_info "执行登录脚本..."
    $PYTHON_PATH "$MAIN_SCRIPT"
    
    if [ $? -eq 0 ]; then
        print_info "脚本执行完成"
    else
        print_error "脚本执行失败，请检查配置和网络连接"
    fi
}

# 显示帮助信息
show_help() {
    echo "校园网自动登录CRON设置脚本"
    echo ""
    echo "用法: $0 [选项]"
    echo ""
    echo "选项:"
    echo "  setup     设置CRON任务（默认）"
    echo "  show      显示当前CRON任务"
    echo "  remove    删除CRON任务"
    echo "  test      测试登录脚本"
    echo "  help      显示此帮助信息"
    echo ""
    echo "示例:"
    echo "  $0 setup    # 设置自动登录任务"
    echo "  $0 test     # 测试登录功能"
    echo "  $0 remove   # 删除自动登录任务"
}

# 主函数
main() {
    case "${1:-setup}" in
        "setup")
            check_script
            check_config
            setup_cron
            ;;
        "show")
            show_cron
            ;;
        "remove")
            remove_cron
            ;;
        "test")
            check_script
            test_script
            ;;
        "help")
            show_help
            ;;
        *)
            print_error "未知选项: $1"
            show_help
            exit 1
            ;;
    esac
}

# 检查是否以root权限运行（某些系统可能需要）
if [ "$EUID" -eq 0 ]; then
    print_warning "检测到以root权限运行，请确认这是您想要的"
fi

# 执行主函数
main "$@"