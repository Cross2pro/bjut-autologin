#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
北京工业大学校园网自动连接工具 - 配置文件版本
账号来源优先级: ~/.config/bjut/accounts.json 的默认账号 > config.py
"""

import os
from bjut_auto_login import BJUTAutoLogin


def resolve_account():
    """优先使用多账号库里的默认账号，回退到 config.py。"""
    try:
        import accounts
        acc = accounts.default_account()
        if acc and acc.get("username") and acc.get("password"):
            return (acc["username"].strip(), acc["password"].strip(),
                    acc.get("network_type") or "wired", acc.get("alias") or "")
    except Exception:
        pass

    from config import BJUT_CONFIG
    return (BJUT_CONFIG.get("username", "").strip(),
            BJUT_CONFIG.get("password", "").strip(),
            BJUT_CONFIG.get("network_type", "wired").strip(), "")


def main():
    """
    使用配置文件的主函数
    """
    print("=" * 50)
    print("    北京工业大学校园网自动连接工具 BY CROSS2PRO")
    print("=" * 50)

    username, password, fallback_network_type, alias = resolve_account()

    # 如果配置中没有设置用户名密码，则提示用户输入
    if not username:
        username = input("请输入学号: ").strip()
    else:
        print(f"使用配置的学号: {username}" + (f" ({alias})" if alias else ""))

    if not password:
        password = input("请输入密码: ").strip()
    else:
        print("使用配置的密码: ******")

    if not username or not password:
        print("❌ 学号和密码不能为空")
        return 1

    # 默认自动识别当前是有线还是无线；若通过 BJUT_NETWORK_TYPE 显式指定则按指定值执行
    forced_type = os.environ.get("BJUT_NETWORK_TYPE", "").strip()
    if forced_type:
        auto_login = BJUTAutoLogin(username, password, network_type=forced_type)
    else:
        auto_login = BJUTAutoLogin(
            username, password,
            network_type="auto",
            fallback_network_type=fallback_network_type,
        )

    # 执行自动登录
    success = auto_login.auto_login()

    if success:
        print("\n🎉 校园网连接成功！可以正常上网了。")
        return 0
    print("\n😞 校园网连接失败，请检查账号密码或网络设置。")
    return 1


if __name__ == "__main__":
    import sys
    sys.exit(main())
