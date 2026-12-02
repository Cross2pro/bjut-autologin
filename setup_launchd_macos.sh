#!/bin/bash
# macOS launchd 零流量守护进程管理脚本
# - 监听 macOS 网络/IP/Wi-Fi/DNS 变化与休眠唤醒，秒级触发重连
# - 每 INTERVAL 秒通过校内免流接口 (/drcom/chkstatus) 心跳探测，0 外网计费流量

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LABEL="local.autologin.bjut"
PLIST_DIR="$HOME/Library/LaunchAgents"
PLIST_PATH="$PLIST_DIR/${LABEL}.plist"
LOG_PATH="$SCRIPT_DIR/launchd.log"
OUT_LOG="$SCRIPT_DIR/launchd.out.log"
ERR_LOG="$SCRIPT_DIR/launchd.err.log"
INTERVAL="${BJUT_WATCH_INTERVAL:-20}"

resolve_python() {
    if [ -x "$SCRIPT_DIR/.venv/bin/python" ]; then
        printf '%s\n' "$SCRIPT_DIR/.venv/bin/python"
    elif [ -x "$SCRIPT_DIR/venv/bin/python" ]; then
        printf '%s\n' "$SCRIPT_DIR/venv/bin/python"
    else
        command -v python3 || command -v python || true
    fi
}

xml_escape() {
    printf '%s' "$1" | sed -e 's/&/\&amp;/g' -e 's/</\&lt;/g' -e 's/>/\&gt;/g'
}

bootout_agent() {
    local uid
    uid="$(id -u)"
    launchctl bootout "gui/$uid/$LABEL" >/dev/null 2>&1 || \
        launchctl unload "$PLIST_PATH" >/dev/null 2>&1 || true
}

install_agent() {
    local py
    py="$(resolve_python)"
    if [ -z "$py" ]; then
        echo "❌ 未找到 Python 解释器"
        exit 1
    fi

    mkdir -p "$PLIST_DIR"
    bootout_agent

    local py_xml watch_xml dir_xml log_xml out_xml err_xml
    py_xml="$(xml_escape "$py")"
    watch_xml="$(xml_escape "$SCRIPT_DIR/bjut_watch.py")"
    dir_xml="$(xml_escape "$SCRIPT_DIR")"
    log_xml="$(xml_escape "$LOG_PATH")"
    out_xml="$(xml_escape "$OUT_LOG")"
    err_xml="$(xml_escape "$ERR_LOG")"

    cat > "$PLIST_PATH" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>${LABEL}</string>
    <key>ProgramArguments</key>
    <array>
        <string>${py_xml}</string>
        <string>-u</string>
        <string>${watch_xml}</string>
        <string>--interval</string>
        <string>${INTERVAL}</string>
        <string>--log</string>
        <string>${log_xml}</string>
    </array>
    <key>WorkingDirectory</key>
    <string>${dir_xml}</string>
    <key>RunAtLoad</key>
    <true/>
    <key>KeepAlive</key>
    <true/>
    <key>ThrottleInterval</key>
    <integer>10</integer>
    <key>StandardOutPath</key>
    <string>${out_xml}</string>
    <key>StandardErrorPath</key>
    <string>${err_xml}</string>
    <key>EnvironmentVariables</key>
    <dict>
        <key>PATH</key>
        <string>/usr/bin:/bin:/usr/sbin:/sbin</string>
        <key>PYTHONWARNINGS</key>
        <string>ignore</string>
    </dict>
    <key>ProcessType</key>
    <string>Background</string>
</dict>
</plist>
EOF

    local uid
    uid="$(id -u)"
    if ! launchctl bootstrap "gui/$uid" "$PLIST_PATH" 2>/dev/null; then
        launchctl load "$PLIST_PATH"
    fi

    echo "✅ 已安装并启动 macOS 零流量守护进程 (${LABEL})"
    echo "   心跳间隔: 每 ${INTERVAL} 秒（校内 /drcom/chkstatus，0 外网流量）"
    echo "   事件监听: macOS 原生 SCDynamicStore（Wi-Fi/IP/DNS 变化 & 休眠唤醒即时触发）"
    echo "   配置文件: $PLIST_PATH"
    echo "   日志文件: $LOG_PATH"
}

uninstall_agent() {
    bootout_agent
    rm -f "$PLIST_PATH"
    echo "✅ 已停止并卸载 macOS 守护进程 (${LABEL})"
}

status_agent() {
    local uid
    uid="$(id -u)"
    echo "配置文件: $PLIST_PATH"
    if [ -f "$PLIST_PATH" ]; then
        echo "Plist 状态: 已安装"
    else
        echo "Plist 状态: 未安装"
    fi
    if launchctl print "gui/$uid/$LABEL" >/dev/null 2>&1; then
        launchctl print "gui/$uid/$LABEL" | grep -E 'state =|pid =|last exit code =' || true
    else
        echo "运行状态: 未加载"
    fi
    if [ -f "$LOG_PATH" ]; then
        echo "--- 最近日志 ---"
        tail -n 10 "$LOG_PATH"
    fi
}

case "${1:-install}" in
    install|restart)
        if [ -n "${2:-}" ]; then
            INTERVAL="$2"
        fi
        install_agent
        ;;
    uninstall|remove)
        uninstall_agent
        ;;
    status)
        status_agent
        ;;
    logs)
        tail -n "${2:-30}" "$LOG_PATH"
        ;;
    *)
        echo "用法: $0 [install [心跳秒数] | restart [心跳秒数] | status | logs [行数] | uninstall]"
        exit 1
        ;;
esac
