#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
配置文件 —— 从环境变量或本地 config.local.py 读取登录信息。

优先级：
  1. 环境变量 BJUT_USERNAME / BJUT_PASSWORD / BJUT_NETWORK_TYPE
  2. 同目录下 config.local.py（已被 .gitignore 排除，不会进仓库）
  3. 都读不到时留空，由 accounts.py 的账号库提供（~/.config/bjut/accounts.json）

注意：不要把真实密码写进这个文件，它在 git 里是公开的。
"""
import os

BJUT_CONFIG = {
    'username': os.environ.get('BJUT_USERNAME', ''),
    'password': os.environ.get('BJUT_PASSWORD', ''),
    'network_type': os.environ.get('BJUT_NETWORK_TYPE', 'wired'),  # wireless: 无线网, wired: 有线网

    # 高级配置（一般不需要修改）
    'encrypt_key': 22,  # 加密密钥
    'timeout': 10,      # 请求超时时间（秒）
    'retry_times': 3,   # 重试次数
}

# 本地覆盖（不提交到仓库）
_local = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'config.local.py')
if os.path.exists(_local):
    _ns = {}
    with open(_local, 'r', encoding='utf-8') as _f:
        exec(compile(_f.read(), _local, 'exec'), _ns)
    for _k, _v in (_ns.get('BJUT_LOCAL_CONFIG') or {}).items():
        BJUT_CONFIG[_k] = _v
