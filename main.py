#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
兼容入口 —— 保留旧版 `python main.py` 调用方式，转发至统一自动登录流程。
"""

import sys
from bjut_auto_login import BJUTAutoLogin
from bjut_auto_login_with_config import main

__all__ = ["BJUTAutoLogin", "main"]

if __name__ == "__main__":
    sys.exit(main())
