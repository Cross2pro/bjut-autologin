#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
北京工业大学校园网零流量守护进程

特性:
  1. 心跳探测严格走校内免流接口 (wlgn/lgn /drcom/chkstatus)，0 字节外网计费流量。
  2. macOS 下基于原生 SystemConfiguration (SCDynamicStore) 监听网卡/IP/Wi-Fi/DNS 变化
     并检测休眠唤醒，断网切换或开盖瞬间自动重连。
  3. 仅在状态切换或发生重连时写日志，并支持日志自动轮转，避免日志膨胀。
  4. 每次重连动态读取默认账号配置（bjut use / bjut add 无需重启守护进程）。
"""

import argparse
import contextlib
import ctypes
import io
import os
import signal
import sys
import threading
import time

from bjut_auto_login import BJUTAutoLogin, ensure_utf8_stdio
from bjut_auto_login_with_config import resolve_account

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None

PROXY_ENV_KEYS = (
    "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY",
    "http_proxy", "https_proxy", "all_proxy",
    "SAND_HTTP_PROXY", "SAND_HTTPS_PROXY", "SAND_ALL_PROXY",
)


def strip_proxy_env():
    """清理代理环境变量，确保校内探测与认证直连校园网。"""
    for key in PROXY_ENV_KEYS:
        os.environ.pop(key, None)
    os.environ["NO_PROXY"] = "*"
    os.environ["no_proxy"] = "*"


class RotatingLogger:
    """带体积轮转的轻量日志器，仅输出状态变更与重连事件。"""

    def __init__(self, log_path=None, quiet=False, max_bytes=2 * 1024 * 1024):
        self.log_path = log_path
        self.quiet = quiet
        self.max_bytes = max_bytes
        self._lock = threading.Lock()
        self._to_stdout = (not quiet) and (not log_path or (sys.stdout is not None and sys.stdout.isatty()))

    def _rotate_if_needed(self):
        if not self.log_path or self.max_bytes <= 0:
            return
        try:
            if os.path.exists(self.log_path) and os.path.getsize(self.log_path) >= self.max_bytes:
                backup = f"{self.log_path}.1"
                os.replace(self.log_path, backup)
        except OSError:
            pass

    def log(self, message):
        ts = time.strftime("%Y-%m-%d %H:%M:%S")
        line = f"[{ts}] {message}"
        with self._lock:
            if self._to_stdout:
                print(line, flush=True)
            if self.log_path:
                try:
                    self._rotate_if_needed()
                    parent = os.path.dirname(os.path.abspath(self.log_path))
                    if parent:
                        os.makedirs(parent, exist_ok=True)
                    with open(self.log_path, "a", encoding="utf-8") as f:
                        f.write(line + "\n")
                except OSError:
                    pass


class MacOSNetworkMonitor:
    """macOS 原生 SCDynamicStore 网络变化监听器（0 流量、0 轮询 CPU）。"""

    _CALLBACK_TYPE = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)
    _K_CF_STRING_ENCODING_UTF8 = 0x08000100

    def __init__(self, on_change):
        self._on_change = on_change
        self._thread = None
        self._cf = None
        self._runloop = None
        self._ready = threading.Event()
        self._started_ok = False

    def start(self):
        if sys.platform != "darwin":
            return False
        self._thread = threading.Thread(target=self._run, name="macos-net-monitor", daemon=True)
        self._thread.start()
        self._ready.wait(timeout=3.0)
        return self._started_ok

    def stop(self):
        cf = self._cf
        rl = self._runloop
        if cf is not None and rl:
            try:
                cf.CFRunLoopStop(rl)
            except Exception:
                pass
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=2.0)

    def _run(self):
        cf_refs = []
        store = None
        src = None
        try:
            cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
            sc = ctypes.CDLL("/System/Library/Frameworks/SystemConfiguration.framework/SystemConfiguration")
            self._cf = cf

            cf.CFStringCreateWithCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32]
            cf.CFStringCreateWithCString.restype = ctypes.c_void_p
            cf.CFArrayCreate.argtypes = [
                ctypes.c_void_p,
                ctypes.POINTER(ctypes.c_void_p),
                ctypes.c_long,
                ctypes.c_void_p,
            ]
            cf.CFArrayCreate.restype = ctypes.c_void_p
            cf.CFRunLoopGetCurrent.restype = ctypes.c_void_p
            cf.CFRunLoopAddSource.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
            cf.CFRunLoopStop.argtypes = [ctypes.c_void_p]
            cf.CFRunLoopRun.argtypes = []
            cf.CFRelease.argtypes = [ctypes.c_void_p]

            sc.SCDynamicStoreCreate.argtypes = [
                ctypes.c_void_p, ctypes.c_void_p, self._CALLBACK_TYPE, ctypes.c_void_p
            ]
            sc.SCDynamicStoreCreate.restype = ctypes.c_void_p
            sc.SCDynamicStoreSetNotificationKeys.argtypes = [
                ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p
            ]
            sc.SCDynamicStoreSetNotificationKeys.restype = ctypes.c_bool
            sc.SCDynamicStoreCreateRunLoopSource.argtypes = [
                ctypes.c_void_p, ctypes.c_void_p, ctypes.c_long
            ]
            sc.SCDynamicStoreCreateRunLoopSource.restype = ctypes.c_void_p

            common_modes = ctypes.c_void_p.in_dll(cf, "kCFRunLoopCommonModes")

            def make_cfstr(text):
                ref = cf.CFStringCreateWithCString(
                    None, text.encode("utf-8"), self._K_CF_STRING_ENCODING_UTF8
                )
                if ref:
                    cf_refs.append(ref)
                return ref

            def make_cfarr(items):
                arr_t = ctypes.c_void_p * len(items)
                ref = cf.CFArrayCreate(None, arr_t(*items), len(items), None)
                if ref:
                    cf_refs.append(ref)
                return ref

            @self._CALLBACK_TYPE
            def _callback(_store, _changed_keys, _info):
                try:
                    self._on_change()
                except Exception:
                    pass

            # Keep callback object alive for the entire runloop lifetime
            self._cb_ref = _callback

            name = make_cfstr("bjut-autologin-watcher")
            store = sc.SCDynamicStoreCreate(None, name, _callback, None)
            if not store:
                self._ready.set()
                return

            keys = make_cfarr([
                make_cfstr("State:/Network/Global/IPv4"),
                make_cfstr("State:/Network/Global/DNS"),
            ])
            patterns = make_cfarr([
                make_cfstr("State:/Network/Interface/[^/]+/IPv4"),
                make_cfstr("State:/Network/Interface/[^/]+/AirPort"),
                make_cfstr("State:/Network/Interface/[^/]+/Link"),
            ])

            if not sc.SCDynamicStoreSetNotificationKeys(store, keys, patterns):
                self._ready.set()
                return

            src = sc.SCDynamicStoreCreateRunLoopSource(None, store, 0)
            if not src:
                self._ready.set()
                return

            rl = cf.CFRunLoopGetCurrent()
            self._runloop = rl
            cf.CFRunLoopAddSource(rl, src, common_modes)
            self._started_ok = True
            self._ready.set()
            cf.CFRunLoopRun()
        except Exception:
            self._ready.set()
        finally:
            self._runloop = None
            cf = self._cf
            if cf is not None:
                for ref in (src, store):
                    if ref:
                        try:
                            cf.CFRelease(ref)
                        except Exception:
                            pass
                for ref in reversed(cf_refs):
                    try:
                        cf.CFRelease(ref)
                    except Exception:
                        pass


class CampusWatcher:
    """零外网流量校园网守护循环。"""

    def __init__(
        self,
        interval=20.0,
        unreachable_interval=60.0,
        debounce=1.5,
        account=None,
        network_type="",
        logger=None,
        probe_client=None,
    ):
        self.interval = max(5.0, float(interval))
        self.unreachable_interval = max(self.interval, float(unreachable_interval))
        self.debounce = max(0.0, float(debounce))
        self.account = account
        self.network_type = (network_type or "").strip()
        self.logger = logger or RotatingLogger()
        self.probe_client = probe_client or BJUTAutoLogin("", "", network_type=self.network_type or "auto")

        self.last_state = None
        self.fail_count = 0
        self._missing_account_logged = False
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._pending_trigger = None
        self._trigger_lock = threading.Lock()

    def notify_network_event(self):
        """由系统网络监听器调用，触发防抖后的立即探测。"""
        with self._trigger_lock:
            self._pending_trigger = "network-event"
        self._wake_event.set()

    def stop(self):
        self._stop_event.set()
        self._wake_event.set()

    def _build_login_client(self, username, password, fallback_network_type, preferred_portal):
        forced_type = (self.network_type or os.environ.get("BJUT_NETWORK_TYPE", "")).strip()
        if forced_type and forced_type.lower() != "auto":
            client = BJUTAutoLogin(username, password, network_type=forced_type)
        else:
            client = BJUTAutoLogin(
                username,
                password,
                network_type="auto",
                fallback_network_type=fallback_network_type,
            )
        client._preferred_portal = preferred_portal
        return client

    def _next_retry_delay(self):
        return min(5.0 * (2 ** max(0, self.fail_count - 1)), self.unreachable_interval)

    def check_once(self, trigger="heartbeat"):
        """
        执行一次严格 0 外网流量的校内探测，并在确认掉线时自动登录。
        :return: 下一次等待间隔（秒）
        """
        if trigger in ("network-event", "wake"):
            # 网络切换或休眠唤醒后关闭可能半开的旧 TCP 连接池，避免复用死连接卡住超时
            try:
                self.probe_client.session.close()
            except Exception:
                pass

        state, v46ip, portal = self.probe_client.check_campus_status(timeout=3)

        if state == "online":
            self.fail_count = 0
            self._missing_account_logged = False
            if self.last_state != "online":
                self.logger.log(
                    f"✔ 校园网已认证在线 (v46ip={v46ip or '-'}, 门户={portal}, 触发={trigger})"
                )
            self.last_state = "online"
            return self.interval

        if state == "unreachable":
            self.fail_count = 0
            if self.last_state != "unreachable":
                self.logger.log(
                    f"○ 校内门户不可达（可能已离开校园网或网络尚未就绪），静默等待恢复 (触发={trigger})"
                )
            self.last_state = "unreachable"
            return self.unreachable_interval

        # state == "offline": 在校园网内且未认证，立刻执行自动登录
        self.logger.log(
            f"⚠ 检测到校园网掉线/未认证 (触发={trigger}, v46ip={v46ip or '-'}, 门户={portal})，开始自动重连..."
        )
        username, password, fallback_network_type, alias = resolve_account(self.account)
        if not username or not password:
            if not self._missing_account_logged:
                self.logger.log("✘ 未找到可用校园网账号，请先运行 `bjut add` 配置账号")
                self._missing_account_logged = True
            self.last_state = "offline"
            return self.unreachable_interval
        self._missing_account_logged = False

        t0 = time.monotonic()
        login_client = self._build_login_client(username, password, fallback_network_type, portal)
        login_client.close_captive_window()

        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                ok = login_client.login(v46ip=v46ip)
        except Exception as e:
            ok = False
            buf.write(f"登录异常: {BJUTAutoLogin._redact_sensitive(e)}\n")
        finally:
            login_client.close_captive_window()

        elapsed = time.monotonic() - t0
        alias_txt = f" ({alias})" if alias else ""
        net_label = "有线网" if login_client.network_type == "wired" else "无线网"

        if ok:
            # 0 外网流量复核：短暂等待后再次查询校内 chkstatus
            time.sleep(1.0)
            verify_state, verify_ip, verify_portal = self.probe_client.check_campus_status(timeout=3)
            self.fail_count = 0
            self.last_state = "online"
            self.logger.log(
                f"✔ 自动重连成功 (账号={username}{alias_txt}, 类型={net_label}, "
                f"v46ip={verify_ip or v46ip or '-'}, 复核={verify_state}, 门户={verify_portal or portal}, 耗时={elapsed:.1f}s)"
            )
            return self.interval

        self.last_state = "offline"
        self.fail_count += 1
        retry_in = self._next_retry_delay()
        detail_lines = [ln.strip() for ln in buf.getvalue().splitlines() if ln.strip()]
        summary = " | ".join(detail_lines[-2:]) if detail_lines else "无详细输出"
        self.logger.log(
            f"✘ 自动重连失败 (第{self.fail_count}次, 耗时={elapsed:.1f}s)，将在 {retry_in:.0f}s 后重试 | {summary}"
        )
        return retry_in

    def run_forever(self, enable_macos_events=True):
        """运行常驻守护循环，直到收到停止信号。"""
        monitor = None
        events_enabled = False
        if enable_macos_events and sys.platform == "darwin":
            monitor = MacOSNetworkMonitor(self.notify_network_event)
            events_enabled = monitor.start()

        self.logger.log(
            f"🚀 校园网零流量守护进程启动 "
            f"(校内0流量心跳={self.interval:.0f}s, 离校静默间隔={self.unreachable_interval:.0f}s, "
            f"macOS事件监听={'已启用' if events_enabled else '未启用'})"
        )

        trigger = "startup"
        try:
            while not self._stop_event.is_set():
                wait_seconds = self.check_once(trigger=trigger)
                if self._stop_event.is_set():
                    break

                wall0 = time.time()
                mono0 = time.monotonic()
                woke = self._wake_event.wait(timeout=wait_seconds)
                if self._stop_event.is_set():
                    break

                if woke:
                    self._wake_event.clear()
                    # 防抖：合并短时间内连续触发的网卡/IP/DNS事件
                    if self.debounce > 0:
                        if self._stop_event.wait(timeout=self.debounce):
                            break
                        self._wake_event.clear()
                    with self._trigger_lock:
                        trigger = self._pending_trigger or "network-event"
                        self._pending_trigger = None
                    # 网络变化时重置失败退避，立即尝试
                    self.fail_count = 0
                else:
                    sleep_gap = (time.time() - wall0) - (time.monotonic() - mono0)
                    if sleep_gap > 5.0:
                        trigger = "wake"
                        self.fail_count = 0
                    else:
                        trigger = "heartbeat"
        finally:
            if monitor is not None:
                monitor.stop()
            try:
                self.probe_client.session.close()
            except Exception:
                pass
            self.logger.log("🛑 校园网零流量守护进程已停止")


def _acquire_single_instance_lock(lock_path):
    """获取单实例文件锁，防止重复启动守护进程。"""
    if fcntl is None:
        return None
    parent = os.path.dirname(os.path.abspath(lock_path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    fp = open(lock_path, "a+", encoding="utf-8")
    try:
        fcntl.flock(fp.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        fp.close()
        return False
    fp.seek(0)
    fp.truncate()
    fp.write(f"{os.getpid()}\n")
    fp.flush()
    return fp


def parse_args(argv=None):
    default_interval = float(os.environ.get("BJUT_WATCH_INTERVAL", "20"))
    default_unreachable = float(os.environ.get("BJUT_UNREACHABLE_INTERVAL", "60"))
    parser = argparse.ArgumentParser(
        description="北京工业大学校园网零流量守护进程（校内 chkstatus 0 外网流量心跳 + macOS 网络事件即时触发）"
    )
    parser.add_argument(
        "-i", "--interval", type=float, default=default_interval,
        help="校内零流量心跳间隔（秒，默认 20，最小 5）",
    )
    parser.add_argument(
        "--unreachable-interval", type=float, default=default_unreachable,
        help="离开校园网/门户不可达时的静默探测间隔（秒，默认 60）",
    )
    parser.add_argument(
        "--debounce", type=float, default=1.5,
        help="网络事件防抖等待时间（秒，默认 1.5）",
    )
    parser.add_argument(
        "-a", "--account", default=None,
        help="可选：固定使用指定学号或别名（默认动态跟随 bjut use 的默认账号）",
    )
    parser.add_argument(
        "-t", "--type", dest="network_type", default="",
        help="指定网络类型：auto / wired / wireless",
    )
    parser.add_argument(
        "--log", dest="log_path", default=None,
        help="日志文件路径（自动按 2MB 轮转）",
    )
    parser.add_argument(
        "-q", "--quiet", action="store_true",
        help="静默模式（仅写日志文件，不输出到终端）",
    )
    parser.add_argument(
        "--once", action="store_true",
        help="仅执行一次零流量校内探测（并在掉线时登录）后退出",
    )
    parser.add_argument(
        "--no-events", action="store_true",
        help="禁用 macOS 系统网络事件监听，仅使用校内零流量心跳",
    )
    return parser.parse_args(argv)


def main(argv=None):
    ensure_utf8_stdio()
    strip_proxy_env()
    args = parse_args(argv)

    script_dir = os.path.dirname(os.path.abspath(__file__))
    logger = RotatingLogger(log_path=args.log_path, quiet=args.quiet)

    lock_fp = None
    if not args.once:
        lock_path = os.path.join(script_dir, ".watch.lock")
        lock_fp = _acquire_single_instance_lock(lock_path)
        if lock_fp is False:
            logger.log("ℹ 守护进程已在运行中，跳过重复启动")
            return 0

    watcher = CampusWatcher(
        interval=args.interval,
        unreachable_interval=args.unreachable_interval,
        debounce=args.debounce,
        account=args.account,
        network_type=args.network_type,
        logger=logger,
    )

    def _handle_signal(_signum, _frame):
        watcher.stop()

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(sig, _handle_signal)
        except (ValueError, OSError):
            pass

    try:
        if args.once:
            watcher.check_once(trigger="once")
            return 0 if watcher.last_state != "offline" else 1
        watcher.run_forever(enable_macos_events=(not args.no_events))
        return 0
    finally:
        if lock_fp not in (None, False):
            try:
                fcntl.flock(lock_fp.fileno(), fcntl.LOCK_UN)
                lock_fp.close()
            except OSError:
                pass


if __name__ == "__main__":
    sys.exit(main())
