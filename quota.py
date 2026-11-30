#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
北工大自助服务系统 (jfself.bjut.edu.cn) 额度查询

登录流程:
  1. GET  /Self/login/?302=LI                      -> 拿 JSESSIONID 和 checkcode
  2. GET  /Self/login/randomCode                   -> 验证码图片 (4 位数字)
  3. POST /Self/login/verify;jsessionid=...        -> account/password/checkcode/code
  4. GET  /Self/dashboard                          -> 已用流量/可用流量/消费保护/余额
     GET  /Self/service/consumeProtect             -> 本周期消费限额

额度换算:
  真实可用额度 = 可用流量 + min(消费保护限额, 账户余额) / 单价
  单价 0.001 元/MB (即 0.1 分/MB)
"""

import os
import re
import subprocess
import sys
import tempfile

import requests

BASE = "https://jfself.bjut.edu.cn"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
      "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

# 套餐超额单价: 0.1 分/MB = 0.001 元/MB
RATE_YUAN_PER_MB = 0.001

_OCR_BIN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "captcha_ocr")


class LoginError(Exception):
    pass


class QuotaError(Exception):
    pass


def _session():
    s = requests.Session()
    s.trust_env = False          # 不读系统代理，直连校园网
    s.proxies = {}
    s.headers.update({"User-Agent": UA,
                      "Accept-Language": "zh-CN,zh;q=0.9"})
    return s


def _ocr(png_path: str) -> str:
    """识别验证码，返回 4 位数字。macOS 用 Vision，其它平台用 ddddocr。"""
    if sys.platform == "darwin" and os.path.exists(_OCR_BIN):
        try:
            out = subprocess.run([_OCR_BIN, png_path], capture_output=True,
                                 text=True, timeout=10).stdout
        except Exception as e:
            raise LoginError("验证码识别失败: %s" % e)
        return re.sub(r"\D", "", out or "")[:4]

    try:
        with open(png_path, "rb") as f:
            raw = f.read()
        out = _get_ddddocr().classification(raw)
    except ImportError:
        raise LoginError("验证码识别组件缺失：非 macOS 平台需要 ddddocr "
                         "（./.venv/bin/pip install ddddocr）")
    except Exception as e:
        raise LoginError("验证码识别失败(ddddocr): %s" % e)
    return re.sub(r"\D", "", out or "")[:4]


_DDDDOCR = None


def _get_ddddocr():
    """ddddocr 初始化要加载 onnx 模型，进程内复用。"""
    global _DDDDOCR
    if _DDDDOCR is None:
        import ddddocr
        _DDDDOCR = ddddocr.DdddOcr(show_ad=False)
    return _DDDDOCR


def login(username: str, password: str, session=None, max_retry: int = 5):
    """
    登录自助服务系统，返回已认证的 requests.Session。
    验证码识别错误会自动重试。
    """
    s = session or _session()
    last_err = None
    for attempt in range(max_retry):
        try:
            r = s.get(BASE + "/Self/login/?302=LI", timeout=15)
            m_cc = re.search(r'name="checkcode" value="([^"]*)"', r.text)
            m_act = re.search(r'action="([^"]*)"', r.text)
            if not m_cc or not m_act:
                raise LoginError("登录页结构异常（未找到 checkcode/action）")

            fd, img = tempfile.mkstemp(suffix=".png")
            os.close(fd)
            try:
                g = s.get(BASE + "/Self/login/randomCode",
                          params={"t": attempt + 0.13}, timeout=15)
                with open(img, "wb") as f:
                    f.write(g.content)
                code = _ocr(img)
            finally:
                try:
                    os.unlink(img)
                except OSError:
                    pass

            if len(code) != 4:
                last_err = "验证码识别结果异常: %r" % code
                continue

            s.post(BASE + m_act.group(1), timeout=15, allow_redirects=False, data={
                "account": username,
                "password": password,
                "foo": "",
                "bar": "",
                "checkcode": m_cc.group(1),
                "code": code,
            })

            d = s.get(BASE + "/Self/dashboard", timeout=15, allow_redirects=False)
            if d.status_code == 200 and 'name="password"' not in d.text:
                return s
            last_err = "账号或密码错误"
        except requests.RequestException as e:
            last_err = "网络错误: %s" % e
    raise LoginError(last_err or "登录失败")


def _num(html: str, label: str):
    """从 dashboard 的 <dt>值</dt><dd>标签</dd> 里取数字。"""
    m = re.search(
        r'<dt>\s*([\d.\-]+)\s*(?:<small class="unit">\s*([^<]*)</small>)?\s*</dt>\s*'
        r'<dd>\s*' + re.escape(label) + r'\s*</dd>', html)
    if not m:
        return None
    return float(m.group(1))


def _parse_dashboard(html: str) -> dict:
    return {
        "used_mb": _num(html, "已用流量"),
        "left_mb": _num(html, "可用流量"),
        "protect_yuan": _num(html, "消费保护"),
        "balance_yuan": _num(html, "账户余额"),
    }


def _parse_protect(html: str):
    """
    从消费保护页取“本周期消费限额”。
    999999 表示不限制；0 也表示未设置限制。
    返回 (限额金额 或 None 表示不限, 本周期已消费)
    """
    seg = html
    m = re.search(r'本周期消费限额：.*?<p class="form-control-static">\s*([\d.]+)', html, re.S)
    limit = float(m.group(1)) if m else 0.0
    m2 = re.search(r'本周期累计消费：.*?<p class="form-control-static">\s*([\d.]+)', html, re.S)
    used = float(m2.group(1)) if m2 else 0.0
    if limit <= 0 or limit >= 999999:
        return None, used
    return limit, used


def _parse_user_json(html: str) -> dict:
    """从页面内嵌的 window.user JSON 里取套餐信息。"""
    m = re.search(r'\(function \(user\) \{\s*window\.user = user \|\| \{\};\s*\}\)\s*'
                  r'\((.*?)\)\s*;', html, re.S)
    if not m:
        return {}
    try:
        import json
        return json.loads(m.group(1))
    except Exception:
        return {}


def fetch_online(session) -> list:
    """
    获取当前在线设备列表 (/Self/dashboard/getOnlineList)。
    返回 [{'ip','mac','login_time','use_time_s','down_mb','up_mb','terminal'}]
    """
    try:
        r = session.get(BASE + "/Self/dashboard/getOnlineList", timeout=15,
                        headers={"X-Requested-With": "XMLHttpRequest"},
                        params={"pageSize": 100, "pageNumber": 1})
        raw = r.json()
    except Exception:
        return []
    if not isinstance(raw, list):
        return []

    out = []
    for d in raw:
        try:
            out.append({
                "ip": d.get("ip") or "-",
                "mac": (d.get("mac") or "-").upper(),
                "login_time": d.get("loginTime") or "-",
                "use_time_s": int(d.get("useTime") or 0),
                "down_mb": int(d.get("downFlow") or 0) / 1024.0,
                "up_mb": int(d.get("upFlow") or 0) / 1024.0,
                "terminal": (d.get("terminalType") or "").lstrip("#") or "-",
            })
        except (TypeError, ValueError):
            continue
    # 上线早的排前面
    out.sort(key=lambda x: x["login_time"])
    return out


def fmt_duration(sec: int) -> str:
    d, rem = divmod(int(sec), 86400)
    h, rem = divmod(rem, 3600)
    m = rem // 60
    if d:
        return "%d 天 %d 小时" % (d, h)
    if h:
        return "%d 小时 %d 分" % (h, m)
    return "%d 分" % m


def local_ips() -> set:
    """本机所有 IPv4，用于在设备列表里标记“这台”。"""
    import socket
    ips = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass
    # UDP connect 不会真的发包，只用来让内核选出口地址
    for probe in ("10.19.7.254", "8.8.8.8", "114.114.114.114"):
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                s.connect((probe, 80))
                ips.add(s.getsockname()[0])
            finally:
                s.close()
        except OSError:
            continue
    ips.discard("127.0.0.1")
    return ips


def query(account: dict) -> dict:
    """
    查询单个账号的额度，返回结构化结果。
    """
    s = login(account["username"], account["password"])
    dash = s.get(BASE + "/Self/dashboard", timeout=15).text
    vals = _parse_dashboard(dash)
    user = _parse_user_json(dash)

    # 消费保护限额（None = 不限制）
    protect_limit, cycle_used = _parse_protect(
        s.get(BASE + "/Self/service/consumeProtect", timeout=15).text)

    if vals["used_mb"] is None or vals["left_mb"] is None:
        raise QuotaError("未能解析到流量数据（页面结构可能已变更）")

    group = user.get("userGroup") or {}
    svc = user.get("serviceDefault") or {}

    rate = group.get("flowRate") or RATE_YUAN_PER_MB   # 元/MB
    total_mb = group.get("flowStart") or 0              # 套餐总量 MB
    plan_name = (group.get("userGroupName")
                 or svc.get("defaultName") or "未知套餐")

    used = vals["used_mb"]
    left = vals["left_mb"]
    balance = vals["balance_yuan"] or 0.0

    # 可透支金额 = min(消费保护限额, 账户余额)
    # 消费保护未设置时，实际上限就是账户余额
    if protect_limit is None:
        over_spend_yuan = balance
    else:
        over_spend_yuan = min(protect_limit, balance)

    extra_mb = over_spend_yuan / rate if rate else 0.0
    real_mb = left + extra_mb

    online = fetch_online(s)
    max_dev = group.get("ipMaxCount") or 0

    return {
        "username": account["username"],
        "alias": account.get("alias") or "",
        "name": user.get("userRealName") or "",
        "plan": plan_name,
        "plan_desc": group.get("userGroupDescription") or svc.get("extend") or "",
        "total_mb": total_mb,
        "used_mb": used,
        "left_mb": left,
        "balance_yuan": balance,
        "protect_yuan": vals["protect_yuan"] or 0.0,
        "protect_limit": protect_limit,
        "cycle_used_yuan": cycle_used,
        "rate_yuan_per_mb": rate,
        "over_spend_yuan": over_spend_yuan,
        "over_extra_mb": extra_mb,
        "real_mb": real_mb,
        "used_ratio": (used / total_mb) if total_mb else 0.0,
        "expire": user.get("stopDate") or "",
        "online": online,
        "online_count": len(online),
        "max_devices": max_dev,
    }


# ---------- 展示 ----------

def fmt_gb(mb: float) -> str:
    if mb >= 1024:
        return "%.2f GB" % (mb / 1024.0)
    return "%.0f MB" % mb


def _disp_width(s: str) -> int:
    """按终端显示宽度计算（中文/全角算 2）。"""
    import unicodedata
    w = 0
    for ch in s:
        w += 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
    return w


def _pad(s: str, width: int) -> str:
    s = str(s)
    return s + " " * max(0, width - _disp_width(s))


def render(r: dict, width: int = 58) -> str:
    """把查询结果渲染成终端表格。"""
    inner = width - 2
    lines = []

    title = r["username"]
    if r.get("alias"):
        title += "  (%s)" % r["alias"]
    if r.get("name"):
        title += "  " + r["name"]

    lines.append("╭" + "─" * inner + "╮")
    lines.append("│" + _pad(" " + title, inner) + "│")
    lines.append("├" + "─" * inner + "┤")

    def row(k, v):
        kk = _pad(" " + k, 12)
        lines.append("│" + kk + _pad(str(v), inner - 12) + "│")

    row("套餐", r["plan"])
    row("已用流量", "%s  (%.0f MB)" % (fmt_gb(r["used_mb"]), r["used_mb"]))
    row("套餐剩余", "%s  (%.0f MB)" % (fmt_gb(r["left_mb"]), r["left_mb"]))
    row("账户余额", "%.2f 元" % r["balance_yuan"])

    protect = r["protect_yuan"]
    if r["protect_limit"] is None:
        row("消费保护", "未设置（不限）")
    else:
        row("消费保护", "%.2f 元/月（已用 %.2f）" % (r["protect_limit"],
                                                  r["cycle_used_yuan"]))

    extra = r["over_extra_mb"]
    if extra > 0:
        src = "余额充值" if r["protect_limit"] is None else "保护限额/余额"
        row("可透支", "%s  (%.2f 元 @ %.4g 元/MB)"
            % (fmt_gb(extra), r["over_spend_yuan"], r["rate_yuan_per_mb"]))
        row("透支来源", src)
    else:
        row("可透支", "0（账户余额 %.2f 元）" % r["balance_yuan"])

    lines.append("├" + "─" * inner + "┤")
    row("≈ 真实可用", "%s  (%.0f MB)" % (fmt_gb(r["real_mb"]), r["real_mb"]))

    # 进度条
    pct = max(0.0, min(1.0, r["used_ratio"]))
    n = inner - 4
    filled = int(round(pct * n))
    bar = "█" * filled + "░" * (n - filled)
    lines.append("│" + _pad("  " + bar, inner) + "│")
    lines.append("│" + _pad("  套餐已用 %.1f%%  (%s / %s)"
                            % (pct * 100, fmt_gb(r["used_mb"]),
                               fmt_gb(r["total_mb"])), inner) + "│")

    # ---- 在线设备 ----
    online = r.get("online") or []
    cmax = r.get("max_devices") or 0
    cnt = r.get("online_count", len(online))
    cap_txt = ("%d/%d 台" % (cnt, cmax)) if cmax else ("%d 台" % cnt)
    if cmax and cnt >= cmax:
        cap_txt += " 已满"

    lines.append("├" + "─" * inner + "┤")
    lines.append("│" + _pad(" 在线设备  " + cap_txt, inner) + "│")

    mine = local_ips()
    for i, d in enumerate(online, 1):
        tag = " ⟵ 这台" if d["ip"] in mine else ""
        lines.append("│" + _pad("  %d. %s%s" % (i, d["ip"], tag), inner) + "│")
        lines.append("│" + _pad("     %s · %s" % (fmt_duration(d["use_time_s"]),
                                                 d["terminal"]), inner) + "│")
        if d["mac"] and d["mac"] != "-" and d["mac"] != "0" * 12:
            lines.append("│" + _pad("     MAC %s" % d["mac"], inner) + "│")
    if not online:
        lines.append("│" + _pad("  当前没有在线会话", inner) + "│")
    if cmax and cnt >= cmax:
        lines.append("│" + _pad("  ⚠ 已达上限，新设备将无法登录", inner) + "│")

    lines.append("╰" + "─" * inner + "╯")
    return "\n".join(lines)
