#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
北工大校园网统一管理入口

用法:
  bjut login [-f] [账号]     检测网络并在断网时自动登录（-f 强制重连）
  bjut status                查看当前联网状态与识别到的网卡类型
  bjut quota [账号]          查询额度（含在线设备）
  bjut devices [账号]        查看在线设备
  bjut list                  查看账号列表
  bjut add [账号]            添加账号（不带参数则交互输入）
  bjut rm <账号>             删除账号
  bjut use <账号>            设为默认账号
  bjut info [账号]           查看账号详情
  bjut whoami                当前默认账号
"""

import getpass
import sys

import accounts
import bjut_auto_login_with_config
import bjut_watch
from bjut_auto_login import BJUTAutoLogin, ensure_utf8_stdio
import quota


def _need_accounts():
    data = accounts.load()
    if not data["accounts"]:
        print("还没有任何账号，请先运行: bjut add")
        sys.exit(1)
    return data


def _w(s):
    """终端显示宽度：中文/全角算 2 列。"""
    import unicodedata
    return sum(2 if unicodedata.east_asian_width(c) in ("W", "F") else 1 for c in str(s))


def _p(s, width, align="<"):
    """按显示宽度填充/截断。"""
    s = str(s)
    cur = _w(s)
    if cur > width:
        while _w(s) > width and s:
            s = s[:-1]
        cur = _w(s)
    pad = " " * (width - cur)
    if align == ">":
        return pad + s
    if align == "^":
        left = pad[: len(pad) // 2]
        return left + s + " " * (len(pad) - len(left))
    return s + pad


def cmd_list(args):
    data = accounts.load()
    if not data["accounts"]:
        print("暂无账号。添加: bjut add")
        return 0
    rows = data.get("default") or ""
    cols = [("#", 3, "^"), ("账号", 14, "<"), ("别名", 10, "<"),
            ("网络", 8, "<"), ("默认", 6, "^")]
    top = "╭" + "┬".join("─" * c[1] for c in cols) + "╮"
    mid = "├" + "┼".join("─" * c[1] for c in cols) + "┤"
    bot = "╰" + "┴".join("─" * c[1] for c in cols) + "╯"
    print(top)
    print("│" + "│".join(_p(t, w, a) for t, (_, w, a) in zip([c[0] for c in cols], cols)) + "│")
    print(mid)
    for i, a in enumerate(data["accounts"], 1):
        mark = "★" if a["username"].lower() == rows.lower() else ""
        vals = [i, a["username"], a.get("alias") or "-",
                a.get("network_type") or "-", mark]
        print("│" + "│".join(_p(v, c[1], c[2]) for v, c in zip(vals, cols)) + "│")
    print(bot)
    print("★ 默认登录账号    查询: bjut quota <账号>")
    return 0


def cmd_add(args):
    data = accounts.load()
    if args:
        username = args[0]
    else:
        username = input("学号: ").strip()
    if not username:
        print("学号不能为空")
        return 1

    existing = accounts.get(username)
    if existing and not args[1:]:
        print("账号 %s 已存在，将更新密码。" % username)

    password = args[1] if len(args) > 1 else getpass.getpass("密码: ")
    if not password:
        print("密码不能为空")
        return 1

    alias = args[2] if len(args) > 2 else ""
    if not alias and not args:
        alias = input("别名（可留空）: ").strip()

    net_arg = args[3].strip().lower() if len(args) > 3 else ""
    net = "wireless" if net_arg in ("wireless", "wifi", "wlan") else "wired"
    added = accounts.add(username, password, network_type=net, alias=alias)
    print(("✔ 已添加账号 %s" if added else "✔ 已更新账号 %s") % username)
    if added and len(data["accounts"]) == 0:
        accounts.set_default(username)
        print("  已设为默认账号")
    return 0


def cmd_rm(args):
    if not args:
        print("用法: bjut rm <账号>")
        return 1
    if accounts.remove(args[0]):
        print("✔ 已删除账号 %s" % args[0])
        return 0
    print("✘ 未找到账号 %s" % args[0])
    return 1


def cmd_use(args):
    if not args:
        print("用法: bjut use <账号>")
        return 1
    if accounts.set_default(args[0]):
        print("✔ 默认登录账号已设为 %s" % args[0])
        return 0
    print("✘ 未找到账号 %s" % args[0])
    return 1


def cmd_info(args):
    acc = accounts.resolve(args[0] if args else None)
    if not acc:
        print("未找到账号。用 bjut list 查看已有账号。")
        return 1
    print("账号: %s" % acc["username"])
    print("别名: %s" % (acc.get("alias") or "-"))
    print("密码: %s" % ("*" * len(acc.get("password", "")) if acc.get("password") else "-"))
    print("网络: %s" % acc.get("network_type", "-"))
    print("添加: %s" % acc.get("added", "-"))
    d = accounts.load().get("default") or ""
    print("默认: %s" % ("是" if d.lower() == acc["username"].lower() else "否"))
    return 0


def cmd_login(args):
    """检测联网状态并在需要时登录校园网。"""
    return bjut_auto_login_with_config.main(args)


def cmd_watch(args):
    """启动校内 0 外网流量心跳 + 网络事件监听守护进程。"""
    return bjut_watch.main(args)


def cmd_status(args):
    """查看当前网络连通状态、校园网门户 IP 与网卡识别结果。"""
    client = BJUTAutoLogin("", "", network_type="auto")
    campus_state, v46ip, portal = client.check_campus_status(timeout=3)
    if campus_state == "online":
        online = True
        print("门户状态: ✔ 校园网已认证在线 (%s, 0外网流量探测)" % portal)
    elif campus_state == "offline":
        online = False
        print("门户状态: ✘ 校园网未认证 / 已掉线 (%s)" % portal)
    else:
        online = client.check_network_status(allow_external_fallback=True)
        print("外网状态: %s (校内门户不可达)" % ("✔ 已连接互联网" if online else "✘ 未联网"))
    if not v46ip and campus_state != "unreachable":
        v46ip = client.get_v46ip()
    if v46ip:
        print("门户 IP : %s" % v46ip)
    detected, detail = client.detect_network_type(v46ip=v46ip)
    print("识别类型: %s (%s)" % ("有线网 (wired)" if detected == "wired" else "无线网 (wireless)", detail))
    acc = accounts.default_account()
    if acc:
        alias_txt = f" ({acc['alias']})" if acc.get("alias") else ""
        print(f"默认账号: {acc['username']}{alias_txt}")
    else:
        print("默认账号: 未设置（运行 bjut add 添加）")
    return 0 if online else 1


def cmd_whoami(args):
    acc = accounts.default_account()
    if not acc:
        print("尚未设置默认账号")
        return 1
    print(acc["username"] + ("  (%s)" % acc["alias"] if acc.get("alias") else ""))
    return 0


def cmd_quota(args):
    _need_accounts()
    acc = accounts.resolve(args[0] if args else None)
    if not acc:
        print("✘ 未找到账号 %s，用 bjut list 查看" % (args[0] if args else ""))
        return 1
    try:
        r = quota.query(acc)
    except quota.LoginError as e:
        print("✘ 登录失败: %s" % e)
        return 1
    except quota.QuotaError as e:
        print("✘ 查询失败: %s" % e)
        return 1
    except Exception as e:
        print("✘ 出错: %s: %s" % (type(e).__name__, e))
        return 1

    print(quota.render(r))
    if r.get("plan_desc"):
        print("  " + r["plan_desc"])
    if r.get("expire"):
        print("  套餐到期: %s" % r["expire"])
    return 0


def cmd_devices(args):
    """只列在线设备。"""
    _need_accounts()
    acc = accounts.resolve(args[0] if args else None)
    if not acc:
        print("✘ 未找到账号 %s，用 bjut list 查看" % (args[0] if args else ""))
        return 1
    try:
        r = quota.query(acc)
    except quota.LoginError as e:
        print("✘ 登录失败: %s" % e)
        return 1
    except Exception as e:
        print("✘ 出错: %s: %s" % (type(e).__name__, e))
        return 1

    online, cmax = r["online"], r["max_devices"]
    cnt = len(online)
    head = "%s  在线设备 %d" % (r["username"], cnt)
    if cmax:
        head += "/%d" % cmax
    print(head + ("  ⚠ 已满" if cmax and cnt >= cmax else ""))
    if not online:
        print("  当前没有在线会话")
        return 0
    mine = quota.local_ips()
    for i, d in enumerate(online, 1):
        tag = "  ⟵ 这台" if d["ip"] in mine else ""
        print("  %d. %s%s" % (i, d["ip"], tag))
        print("     上线 %s   已在线 %s   %s"
              % (d["login_time"], quota.fmt_duration(d["use_time_s"]), d["terminal"]))
        print("     流量 ↓%s  ↑%s" % (quota.fmt_gb(d["down_mb"]),
                                    quota.fmt_gb(d["up_mb"])))
        if d["mac"] and d["mac"] != "-" and d["mac"] != "0" * 12:
            print("     MAC %s" % d["mac"])
    return 0


COMMANDS = {
    "login": (cmd_login, "探测网络并自动登录 [-f|--force] [账号]"),
    "watch": (cmd_watch, "运行 0 外网流量心跳 + 网络事件监听守护进程 [--interval 20]"),
    "status": (cmd_status, "查看当前网络与门户识别状态"),
    "quota": (cmd_quota, "查询额度（含在线设备）[账号]"),
    "devices": (cmd_devices, "查看在线设备 [账号]"),
    "list": (cmd_list, "查看账号列表"),
    "add": (cmd_add, "添加账号 [账号] [密码] [别名] [wired|wireless]"),
    "rm": (cmd_rm, "删除账号 <账号>"),
    "use": (cmd_use, "设为默认账号 <账号>"),
    "info": (cmd_info, "查看账号详情 [账号]"),
    "whoami": (cmd_whoami, "当前默认账号"),
}


def help_text():
    print("北工大校园网管理入口")
    print()
    print("用法: bjut <命令> [参数]")
    print()
    for name, (_, desc) in COMMANDS.items():
        print("  %-8s %s" % (name, desc))
    print()
    print("示例:")
    print("  bjut login              检测网络并在断网时登录")
    print("  bjut login -f           跳过检测强制重新登录")
    print("  bjut quota              查询默认账号额度")
    print("  bjut quota S202500000   查询指定账号")
    print("  bjut add S202500000     添加账号")


def main(argv):
    ensure_utf8_stdio()
    if not argv or argv[0] in ("-h", "--help", "help"):
        help_text()
        return 0
    cmd = argv[0]
    if cmd not in COMMANDS:
        print("未知命令: %s" % cmd)
        help_text()
        return 1
    fn, _ = COMMANDS[cmd]
    return fn(argv[1:])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
