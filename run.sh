#!/bin/bash
# 快捷指令: 探测校园网断网并自动重连
# - 由 launchd / cron / systemd 定时调用（无终端或 -q，只写日志）
# - 也可在终端手动执行: autologin [-q] [-f]（同时打印到屏幕）
set -u

DEST="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PY="$DEST/.venv/bin/python"
[ -x "$PY" ] || PY="$DEST/venv/bin/python"
[ -x "$PY" ] || PY="$(command -v python3 || command -v python)"

LOG="$DEST/launchd.log"
LOCK="$DEST/.run.lock"

QUIET=0
PY_ARGS=()
for arg in "$@"; do
    case "$arg" in
        -q|--quiet)
            QUIET=1
            ;;
        -f|--force)
            PY_ARGS+=("--force")
            ;;
        *)
            PY_ARGS+=("$arg")
            ;;
    esac
done

ts() { date '+%Y-%m-%d %H:%M:%S'; }

# 终端里运行时（stdout 是 tty 且未传 -q）同时输出到屏幕和日志；后台运行时只写日志
if [ -t 1 ] && [ "$QUIET" -eq 0 ]; then
    INTERACTIVE=1
else
    INTERACTIVE=0
    PY_ARGS+=("--non-interactive")
fi

say() {
    if [ "$INTERACTIVE" = 1 ]; then
        printf '%s\n' "$*" | tee -a "$LOG"
    else
        printf '%s\n' "$*" >> "$LOG"
    fi
}

if [ -z "${PY:-}" ]; then
    say "[$(ts)] ✘ 未找到 Python3 解释器"
    exit 1
fi

# 防止上一次未结束时叠加运行（若锁内 PID 已不存在则自动清理陈旧锁）
if ! mkdir "$LOCK" 2>/dev/null; then
    if [ -f "$LOCK/pid" ]; then
        old_pid="$(cat "$LOCK/pid" 2>/dev/null || true)"
        if [ -n "$old_pid" ] && ! kill -0 "$old_pid" 2>/dev/null; then
            rm -rf "$LOCK" 2>/dev/null
            mkdir "$LOCK" 2>/dev/null || exit 0
        else
            say "[$(ts)] 上一次探测仍在运行，跳过本次"
            exit 0
        fi
    else
        say "[$(ts)] 上一次探测仍在运行，跳过本次"
        exit 0
    fi
fi
printf '%s\n' "$$" > "$LOCK/pid" 2>/dev/null || true
trap 'rm -rf "$LOCK" 2>/dev/null' EXIT

export PYTHONWARNINGS=ignore
# 登录/探测必须直连校园网，清掉所有代理相关环境变量
unset HTTP_PROXY HTTPS_PROXY ALL_PROXY http_proxy https_proxy all_proxy \
      SAND_HTTPS_PROXY SAND_HTTP_PROXY SAND_ALL_PROXY
export NO_PROXY="*" no_proxy="*"

say "===== [$(ts)] 校园网探测开始 ====="

# -u 关闭缓冲，保证终端里实时看到输出
if [ "$INTERACTIVE" = 1 ]; then
    "$PY" -u "$DEST/bjut_auto_login_with_config.py" "${PY_ARGS[@]+"${PY_ARGS[@]}"}" 2>&1 | tee -a "$LOG"
    rc=${PIPESTATUS[0]}
else
    "$PY" -u "$DEST/bjut_auto_login_with_config.py" "${PY_ARGS[@]+"${PY_ARGS[@]}"}" >> "$LOG" 2>&1
    rc=$?
fi

say "===== [$(ts)] 校园网探测结束 (exit=$rc) ====="

if [ "$INTERACTIVE" = 1 ]; then
    if [ "$rc" -eq 0 ]; then
        say "✔ 探测完成，日志: $LOG"
    else
        say "✘ 探测异常退出 (exit=$rc)，详见日志: $LOG"
    fi
    exit "$rc"
fi

# 后台（launchd/cron）运行：不因脚本返回码影响调度
exit 0
