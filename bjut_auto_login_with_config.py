#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
北京工业大学校园网自动连接工具 - 配置文件版本
账号来源优先级: ~/.config/bjut/accounts.json 的默认账号 > config.py
"""

import argparse
import os
import sys
from bjut_auto_login import BJUTAutoLogin, ensure_utf8_stdio


def resolve_account(target=None):
    """优先使用多账号库里的指定/默认账号，回退到 config.py。"""
    try:
        import accounts
        acc = accounts.resolve(target) if target else accounts.default_account()
        if target and not acc:
            return "", "", "wired", ""
        if acc and acc.get("username") and acc.get("password"):
            return (acc["username"].strip(), acc["password"].strip(),
                    acc.get("network_type") or "wired", acc.get("alias") or "")
    except Exception:
        pass

    if target:
        return "", "", "wired", ""

    from config import BJUT_CONFIG
    return (BJUT_CONFIG.get("username", "").strip(),
            BJUT_CONFIG.get("password", "").strip(),
            BJUT_CONFIG.get("network_type", "wired").strip(), "")


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="北京工业大学校园网自动连接工具")
    parser.add_argument("account", nargs="?", default=None, help="可选：指定学号或别名")
    parser.add_argument("-f", "--force", action="store_true", help="跳过外网探测，强制重新登录")
    parser.add_argument("-n", "--non-interactive", action="store_true",
                        help="非交互模式（缺少账号时直接报错退出，用于定时任务）")
    parser.add_argument("-t", "--type", dest="network_type", default="",
                        help="指定网络类型：auto / wired / wireless")
    return parser.parse_args(argv)


def main(argv=None):
    """
    使用配置文件的主函数
    """
    ensure_utf8_stdio()
    args = parse_args(argv)

    print("=" * 50)
    print("    北京工业大学校园网自动连接工具 BY CROSS2PRO")
    print("=" * 50)

    username, password, fallback_network_type, alias = resolve_account(args.account)
    if args.account and not username:
        print(f"❌ 未找到账号: {args.account}（请通过 bjut list 查看已有账号）")
        return 1

    interactive = (not args.non_interactive) and sys.stdin is not None and sys.stdin.isatty()

    # 如果配置中没有设置用户名密码，交互模式下提示输入，后台模式下直接报错退出
    if not username:
        if interactive:
            username = input("请输入学号: ").strip()
        else:
            print("❌ 未配置校园网账号，请先运行 `python bjut.py add` 或配置 config.local.py")
            return 1
    else:
        print(f"使用配置的学号: {username}" + (f" ({alias})" if alias else ""))

    if not password:
        if interactive:
            password = input("请输入密码: ").strip()
        else:
            print("❌ 未配置校园网密码，请先运行 `python bjut.py add` 或配置 config.local.py")
            return 1
    else:
        print("使用配置的密码: ******")

    if not username or not password:
        print("❌ 学号和密码不能为空")
        return 1

    # 默认自动识别当前是有线还是无线；若通过参数或 BJUT_NETWORK_TYPE 显式指定则按指定值执行
    forced_type = (args.network_type or os.environ.get("BJUT_NETWORK_TYPE", "")).strip()
    if forced_type and forced_type.lower() != "auto":
        auto_login = BJUTAutoLogin(username, password, network_type=forced_type)
    else:
        auto_login = BJUTAutoLogin(
            username, password,
            network_type="auto",
            fallback_network_type=fallback_network_type,
        )

    # 执行自动登录
    success = auto_login.auto_login(force=args.force)

    if success:
        print("\n🎉 校园网连接成功！可以正常上网了。")
        return 0
    print("\n😞 校园网连接失败，请检查账号密码或网络设置。")
    return 1


if __name__ == "__main__":
    sys.exit(main())
