#!/bin/bash
# 校园网自动登录 CRON 设置脚本（Linux / Unix）
# 调用 run.sh 执行探测与自动重连，自带代理清理与防并发锁。

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
RUN_SCRIPT="$SCRIPT_DIR/run.sh"
PY="$SCRIPT_DIR/.venv/bin/python"
[ -x "$PY" ] || PY="$SCRIPT_DIR/venv/bin/python"
[ -x "$PY" ] || PY="$(command -v python3 || command -v python || true)"

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m'

print_info()    { echo -e "${GREEN}[INFO]${NC} $1"; }
print_warning() { echo -e "${YELLOW}[WARNING]${NC} $1"; }
print_error()   { echo -e "${RED}[ERROR]${NC} $1"; }

check_script() {
    if [ ! -f "$RUN_SCRIPT" ]; then
        print_error "找不到运行脚本: $RUN_SCRIPT"
        exit 1
    fi
    chmod +x "$RUN_SCRIPT" 2>/dev/null || true
    if [ -z "$PY" ]; then
        print_error "未找到 Python3，请先安装 Python 3.8+ 及 requests"
        exit 1
    fi
    print_info "脚本与 Python 环境检查通过 ($PY)"
}

check_config() {
    local has_acc
    has_acc="$("$PY" -c "import sys; sys.path.insert(0, sys.argv[1]); from bjut_auto_login_with_config import resolve_account; u, p, _, _ = resolve_account(); print('1' if (u and p) else '0')" "$SCRIPT_DIR" 2>/dev/null || echo "0")"
    if [ "$has_acc" != "1" ]; then
        print_warning "尚未检测到已配置的校园网账号"
        print_warning "建议先运行: $PY $SCRIPT_DIR/bjut.py add"
        read -p "是否仍继续设置 CRON 任务？(y/N): " -n 1 -r
        echo
        if [[ ! $REPLY =~ ^[Yy]$ ]]; then
            print_info "已取消设置"
            exit 0
        fi
    fi
}

setup_cron() {
    print_info "开始设置 CRON 定时任务..."
    crontab -l > "/tmp/crontab_backup_$(date +%Y%m%d_%H%M%S)" 2>/dev/null || true
    CURRENT_CRON="$(crontab -l 2>/dev/null || true)"

    if printf '%s\n' "$CURRENT_CRON" | grep -Fq "$SCRIPT_DIR"; then
        print_warning "检测到已存在的校园网自动登录任务"
        read -p "是否替换现有任务？(y/N): " -n 1 -r
        echo
        if [[ $REPLY =~ ^[Yy]$ ]]; then
            CURRENT_CRON="$(printf '%s\n' "$CURRENT_CRON" | grep -Fv "$SCRIPT_DIR" | grep -Fv "校园网自动登录" || true)"
        else
            print_info "保留现有任务，退出设置"
            return 0
        fi
    fi

    CRON_BLOCK="# 校园网自动登录任务 - 每 5 分钟检查一次
*/5 * * * * /bin/bash \"$RUN_SCRIPT\" -q
# 开机后 30 秒自动执行一次校园网登录
@reboot sleep 30 && /bin/bash \"$RUN_SCRIPT\" -q"

    if [ -n "$(printf '%s' "$CURRENT_CRON" | tr -d '[:space:]')" ]; then
        NEW_CRON="$(printf '%s\n' "$CURRENT_CRON" | sed '/^[[:space:]]*$/N;/^\n$/D')
$CRON_BLOCK"
    else
        NEW_CRON="$CRON_BLOCK"
    fi

    printf '%s\n' "$NEW_CRON" | crontab -
    print_info "CRON 任务设置成功！"
    print_info "  - 每 5 分钟自动检测并在断网时重连"
    print_info "  - 开机 30 秒后自动检测登录"
    print_info "  - 运行日志: $SCRIPT_DIR/launchd.log"
}

show_cron() {
    print_info "当前的 CRON 任务："
    crontab -l 2>/dev/null || print_warning "没有找到 CRON 任务"
}

remove_cron() {
    print_info "开始删除校园网自动登录 CRON 任务..."
    CURRENT_CRON="$(crontab -l 2>/dev/null || true)"
    if printf '%s\n' "$CURRENT_CRON" | grep -Fq "$SCRIPT_DIR"; then
        NEW_CRON="$(printf '%s\n' "$CURRENT_CRON" | grep -Fv "$SCRIPT_DIR" | grep -Fv "校园网自动登录" || true)"
        if [ -n "$(printf '%s' "$NEW_CRON" | tr -d '[:space:]')" ]; then
            printf '%s\n' "$NEW_CRON" | crontab -
        else
            crontab -r 2>/dev/null || printf '' | crontab -
        fi
        print_info "CRON 任务删除成功！"
    else
        print_warning "没有找到相关的 CRON 任务"
    fi
}

test_script() {
    print_info "开始测试校园网自动登录脚本..."
    /bin/bash "$RUN_SCRIPT"
}

show_help() {
    echo "校园网自动登录 CRON 设置脚本"
    echo ""
    echo "用法: $0 [setup|show|remove|test|help]"
    echo ""
    echo "  setup     设置 CRON 定时任务（默认）"
    echo "  show      显示当前 CRON 任务"
    echo "  remove    删除 CRON 任务"
    echo "  test      立即测试一次登录流程"
    echo "  help      显示此帮助信息"
}

case "${1:-setup}" in
    setup)  check_script; check_config; setup_cron ;;
    show)   show_cron ;;
    remove) remove_cron ;;
    test)   check_script; test_script ;;
    help|-h|--help) show_help ;;
    *) print_error "未知选项: $1"; show_help; exit 1 ;;
esac
