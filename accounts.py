#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
账户存储层 —— 多账号管理与默认账号

数据位置: ~/.config/bjut/accounts.json
结构:
{
  "default": "S202500000",
  "accounts": [
    {"username": "S202500000", "password": "...", "network_type": "wired",
     "alias": "主号", "added": "2026-11-15T13:00:00"}
  ]
}
"""

import json
import os
import stat
import sys
from datetime import datetime

CONFIG_DIR = os.environ.get("BJUT_CONFIG_DIR") or os.path.expanduser("~/.config/bjut")
ACCOUNTS_FILE = os.path.join(CONFIG_DIR, "accounts.json")


def _ensure_dir():
    os.makedirs(CONFIG_DIR, exist_ok=True)
    try:
        os.chmod(CONFIG_DIR, 0o700)
    except OSError:
        pass


def load() -> dict:
    """读取账号库；文件不存在时自动从 config.py 迁移当前配置。"""
    if not os.path.exists(ACCOUNTS_FILE):
        return _migrate_from_config()
    with open(ACCOUNTS_FILE, "r", encoding="utf-8") as f:
        data = json.load(f)
    data.setdefault("accounts", [])
    data.setdefault("default", None)
    return data


def _migrate_from_config() -> dict:
    """首次运行时，把原有 config.py 的账号迁移进来。"""
    data = {"default": None, "accounts": []}
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from config import BJUT_CONFIG
        u = (BJUT_CONFIG.get("username") or "").strip()
        p = (BJUT_CONFIG.get("password") or "").strip()
        if u and p:
            data["accounts"].append({
                "username": u,
                "password": p,
                "network_type": BJUT_CONFIG.get("network_type", "wired"),
                "alias": "",
                "added": datetime.now().isoformat(timespec="seconds"),
            })
            data["default"] = u
    except Exception:
        pass
    if data["accounts"]:
        save(data)
    return data


def save(data: dict):
    _ensure_dir()
    tmp = ACCOUNTS_FILE + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, ACCOUNTS_FILE)
    try:
        os.chmod(ACCOUNTS_FILE, stat.S_IRUSR | stat.S_IWUSR)  # 0600
    except OSError:
        pass


def get(username: str):
    data = load()
    for a in data["accounts"]:
        if a["username"].lower() == username.lower():
            return a
    return None


def add(username: str, password: str, network_type: str = "wired", alias: str = "") -> bool:
    """添加或更新账号。返回 True 表示新增。"""
    data = load()
    for a in data["accounts"]:
        if a["username"].lower() == username.lower():
            a["password"] = password
            a["network_type"] = network_type
            if alias:
                a["alias"] = alias
            save(data)
            return False
    data["accounts"].append({
        "username": username,
        "password": password,
        "network_type": network_type,
        "alias": alias,
        "added": datetime.now().isoformat(timespec="seconds"),
    })
    if not data.get("default"):
        data["default"] = username
    save(data)
    return True


def remove(username: str) -> bool:
    data = load()
    before = len(data["accounts"])
    data["accounts"] = [a for a in data["accounts"]
                        if a["username"].lower() != username.lower()]
    if len(data["accounts"]) == before:
        return False
    if (data.get("default") or "").lower() == username.lower():
        data["default"] = data["accounts"][0]["username"] if data["accounts"] else None
    save(data)
    return True


def set_default(username: str) -> bool:
    data = load()
    if not any(a["username"].lower() == username.lower() for a in data["accounts"]):
        return False
    for a in data["accounts"]:
        if a["username"].lower() == username.lower():
            data["default"] = a["username"]
            break
    save(data)
    return True


def default_account():
    data = load()
    d = data.get("default")
    if d:
        for a in data["accounts"]:
            if a["username"].lower() == d.lower():
                return a
    if data["accounts"]:
        return data["accounts"][0]
    return None


def resolve(username=None):
    """把可能的别名或学号解析成账号 dict。"""
    if not username:
        return default_account()
    a = get(username)
    if a:
        return a
    # 按别名匹配
    for acc in load()["accounts"]:
        if acc.get("alias") and acc["alias"] == username:
            return acc
    return None
