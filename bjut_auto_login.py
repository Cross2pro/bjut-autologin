#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
北京工业大学校园网自动连接工具
"""

import locale
import os
import random
import requests
import re
import json
import sys
import time
import subprocess
from urllib.parse import quote


def ensure_utf8_stdio():
    """Windows 默认控制台编码可能为 GBK，输出 emoji/制表符前切为 UTF-8。"""
    if sys.platform != 'win32':
        return
    for stream_name in ('stdout', 'stderr'):
        stream = getattr(sys, stream_name, None)
        if stream is not None and hasattr(stream, 'reconfigure'):
            try:
                stream.reconfigure(encoding='utf-8', errors='replace')
            except Exception:
                pass

class BJUTAutoLogin:
    def __init__(self, username, password, network_type='auto', fallback_network_type='wired'):
        """
        初始化自动登录工具
        :param username: 学号
        :param password: 密码
        :param network_type: 网络类型，支持 auto / wireless / wired
        :param fallback_network_type: 自动检测失败时的回退类型（wireless / wired）
        """
        self.username = username
        self.password = password
        raw_type = str(network_type or 'auto').strip().lower()
        self.auto_detect = (raw_type == 'auto')
        self.fallback_network_type = self.normalize_network_type(fallback_network_type)
        self.network_type = (
            self.fallback_network_type if self.auto_detect
            else self.normalize_network_type(network_type)
        )
        self.session = requests.Session()
        # 校园网门户属于内网认证地址，登录必须直连，强制绕过所有代理。
        # trust_env=False 忽略环境变量/SYSTEM 代理，proxies={} 再兜底一层。
        self.session.trust_env = False
        self.session.proxies = {}
        self.session.headers.update({
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36'
        })
        self._preferred_portal = None

    def normalize_network_type(self, network_type):
        """
        规范化网络类型配置
        """
        aliases = {
            'wire': 'wired',
            'wired': 'wired',
            'ethernet': 'wired',
            'lan': 'wired',
            'wifi': 'wireless',
            'wlan': 'wireless',
            'wireless': 'wireless',
        }
        return aliases.get(str(network_type).strip().lower(), 'wireless')

    @staticmethod
    def _classify_hardware_port(port_name):
        low = port_name.lower()
        if any(v in low for v in ('vethernet', 'hyper-v', 'vmware', 'virtualbox',
                                  'loopback', 'wintun', 'wireguard', 'tap-', 'tunnel', 'utun',
                                  'tailscale', 'zerotier', 'clash', 'mihomo', 'sing-box')):
            return None
        if re.search(r'(?:^|[^a-z0-9])tun\d*(?:[^a-z0-9]|$)', low):
            return None
        if ('wi-fi' in low or 'wifi' in low or 'airport' in low
                or 'wireless' in low or '802.11' in low or 'wlan' in low
                or '无线' in low):
            return 'wireless'
        if 'bridge' in low:
            return None
        if ('ethernet' in low or 'lan' in low or 'usb' in low
                or 'thunderbolt' in low or '802.3' in low
                or 'gbe' in low or 'realtek pcie' in low or '以太网' in low):
            return 'wired'
        return None

    def _macos_hardware_ports(self):
        """返回 macOS 的 {device: (port_name, 'wired'|'wireless')} 映射。"""
        ports = {}
        try:
            out = subprocess.check_output(
                ['/usr/sbin/networksetup', '-listallhardwareports'],
                text=True, stderr=subprocess.DEVNULL, timeout=5
            )
        except Exception:
            return ports

        cur_port = None
        for line in out.splitlines():
            m_port = re.match(r'^Hardware Port:\s*(.+)$', line.strip())
            if m_port:
                cur_port = m_port.group(1).strip()
                continue
            m_dev = re.match(r'^Device:\s*(\S+)$', line.strip())
            if m_dev and cur_port:
                kind = self._classify_hardware_port(cur_port)
                if kind:
                    ports[m_dev.group(1)] = (cur_port, kind)
                cur_port = None
        return ports

    @staticmethod
    def _macos_interface_for_ip(target_ip, candidates):
        """查找持有指定 IPv4 地址的本机网卡。"""
        if not target_ip:
            return None
        for dev in candidates:
            try:
                out = subprocess.check_output(
                    ['/sbin/ifconfig', dev],
                    text=True, stderr=subprocess.DEVNULL, timeout=3
                )
            except Exception:
                continue
            if re.search(rf'\binet\s+{re.escape(target_ip)}\b', out):
                return dev
        return None

    @staticmethod
    def _macos_route_interface(dest):
        try:
            out = subprocess.check_output(
                ['/sbin/route', '-n', 'get', dest],
                text=True, stderr=subprocess.DEVNULL, timeout=3
            )
            m = re.search(r'^\s*interface:\s*(\S+)', out, re.MULTILINE)
            return m.group(1) if m else None
        except Exception:
            return None

    @staticmethod
    def _macos_primary_interface():
        try:
            out = subprocess.check_output(
                ['/usr/sbin/scutil'],
                input='show State:/Network/Global/IPv4\n',
                text=True, stderr=subprocess.DEVNULL, timeout=3
            )
            m = re.search(r'PrimaryInterface\s*:\s*(\S+)', out)
            return m.group(1) if m else None
        except Exception:
            return None

    def _windows_detect_network_type(self, v46ip=None):
        """Windows 下按网卡 IP / 物理介质类型识别有线或无线。"""
        ps_script = (
            "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; "
            "$ips = Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue | "
            "Where-Object { $_.IPAddress -notlike '127.*' -and $_.IPAddress -notlike '169.254.*' }; "
            "$out = foreach ($ip in $ips) { "
            "$ad = Get-NetAdapter -InterfaceIndex $ip.InterfaceIndex -ErrorAction SilentlyContinue; "
            "if ($ad -and $ad.Status -eq 'Up' -and -not $ad.Virtual) { "
            "[PSCustomObject]@{ IP=$ip.IPAddress; Name=$ad.Name; Desc=$ad.InterfaceDescription; Media=[string]$ad.PhysicalMediaType } "
            "} }; "
            "$out | ConvertTo-Json -Compress"
        )
        try:
            creationflags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
            raw = subprocess.check_output(
                ['powershell', '-NoProfile', '-NonInteractive', '-Command', ps_script],
                text=True, encoding='utf-8', errors='replace',
                stderr=subprocess.DEVNULL, timeout=6, creationflags=creationflags
            ).strip()
            if raw:
                items = json.loads(raw)
                if isinstance(items, dict):
                    items = [items]
                # 1) 优先匹配持有 v46ip 的物理网卡
                if v46ip:
                    for item in items:
                        if item.get('IP') == v46ip:
                            label = f"{item.get('Media', '')} {item.get('Name', '')} {item.get('Desc', '')}".strip()
                            kind = self._classify_hardware_port(label)
                            if kind:
                                return kind, f"{item.get('Name')} ({item.get('Desc')}, IP={v46ip})"
                # 2) 回退到当前处于 Up 状态的物理网卡
                for item in items:
                    label = f"{item.get('Media', '')} {item.get('Name', '')} {item.get('Desc', '')}".strip()
                    kind = self._classify_hardware_port(label)
                    if kind:
                        return kind, f"{item.get('Name')} ({item.get('Desc')})"
        except Exception:
            pass

        # 3) 兜底解析 ipconfig 输出
        try:
            creationflags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
            raw_bytes = subprocess.check_output(
                ['ipconfig'], stderr=subprocess.DEVNULL, timeout=4, creationflags=creationflags
            )
            out = None
            for enc in ('utf-8', locale.getpreferredencoding(False) or 'gbk', 'gbk'):
                try:
                    out = raw_bytes.decode(enc)
                    break
                except UnicodeDecodeError:
                    continue
            if out is None:
                out = raw_bytes.decode('gbk', errors='ignore')
            ip_pat = re.compile(rf'(?<!\d){re.escape(v46ip)}(?!\d)') if v46ip else None
            cur_header = None
            for line in out.splitlines():
                if line and not line[0].isspace() and line.rstrip().endswith(':'):
                    cur_header = line.strip().rstrip(':')
                elif cur_header and ip_pat and ip_pat.search(line):
                    kind = self._classify_hardware_port(cur_header)
                    if kind:
                        return kind, f"{cur_header} (IP={v46ip})"
        except Exception:
            pass

        return self.fallback_network_type, f"Windows 未识别物理网卡，使用回退配置({self.fallback_network_type})"

    def _linux_detect_network_type(self, v46ip=None):
        """Linux 下通过 ip 命令与 /sys/class/net 判断有线或无线。"""
        candidates = []
        if v46ip:
            try:
                out = subprocess.check_output(
                    ['ip', '-4', '-o', 'addr', 'show'],
                    text=True, stderr=subprocess.DEVNULL, timeout=3
                )
                for line in out.splitlines():
                    parts = line.split()
                    if len(parts) >= 4 and parts[3].split('/')[0] == v46ip:
                        candidates.append((parts[1], f"IP={v46ip}"))
            except Exception:
                pass

        for target in ('10.21.221.98', '114.114.114.114'):
            try:
                out = subprocess.check_output(
                    ['ip', '-4', 'route', 'get', target],
                    text=True, stderr=subprocess.DEVNULL, timeout=3
                )
                m = re.search(r'\bdev\s+(\S+)', out)
                if m:
                    candidates.append((m.group(1), 'route'))
            except Exception:
                pass

        seen = set()
        for dev, reason in candidates:
            if not dev or dev in seen or dev == 'lo':
                continue
            seen.add(dev)
            if any(dev.startswith(p) for p in ('tun', 'tap', 'docker', 'veth', 'br-', 'virbr', 'wg', 'tailscale')):
                continue
            sys_net = f"/sys/class/net/{dev}"
            if (os.path.isdir(f"{sys_net}/wireless")
                    or os.path.isdir(f"{sys_net}/phy80211")
                    or dev.startswith('wl')):
                return 'wireless', f"{dev} ({reason})"
            if os.path.exists(f"{sys_net}/device") or dev.startswith(('en', 'eth')):
                return 'wired', f"{dev} ({reason})"

        return self.fallback_network_type, f"Linux 未识别物理网卡，使用回退配置({self.fallback_network_type})"

    def detect_network_type(self, v46ip=None):
        """
        自动判断当前走有线还是无线（跨平台：macOS / Windows / Linux）。
        :return: (network_type, detail_str)
        """
        if sys.platform == 'win32':
            return self._windows_detect_network_type(v46ip=v46ip)
        if sys.platform.startswith('linux'):
            return self._linux_detect_network_type(v46ip=v46ip)
        if sys.platform != 'darwin':
            return self.fallback_network_type, f"未知平台({sys.platform})，使用回退配置({self.fallback_network_type})"

        ports = self._macos_hardware_ports()
        if not ports:
            return self.fallback_network_type, f"无法读取网卡列表，使用回退配置({self.fallback_network_type})"

        # 1) 最准确：直接看哪个物理网卡持有 v46ip（即使开了 VPN/TUN 或双网卡并存也准确）
        dev = self._macos_interface_for_ip(v46ip, ports.keys())
        if dev and dev in ports:
            port_name, kind = ports[dev]
            return kind, f"{dev} ({port_name}, IP={v46ip})"

        # 2) 按去往校园网门户的路由 / 系统主接口 / 默认路由判断
        for probe_dev in (
            self._macos_route_interface('lgn.bjut.edu.cn'),
            self._macos_route_interface('wlgn.bjut.edu.cn'),
            self._macos_primary_interface(),
            self._macos_route_interface('default'),
        ):
            if probe_dev and probe_dev in ports:
                port_name, kind = ports[probe_dev]
                return kind, f"{probe_dev} ({port_name})"

        return self.fallback_network_type, f"未识别物理网卡，使用回退配置({self.fallback_network_type})"
        
    def enc_pwd(self, password, key=22):
        """
        密码加密函数，基于提供的JavaScript算法
        :param password: 原始密码
        :param key: 加密密钥，默认为22
        :return: 加密后的密码
        """
        if not password:
            return ""
        
        if len(password) > 512:
            return "-1"
        
        encrypted = ""
        for char in password:
            # 获取字符的ASCII码并与key进行异或运算
            ch = ord(char) ^ key
            # 转换为16进制字符串
            hex_str = hex(ch)[2:]  # 去掉'0x'前缀
            # 如果长度为1，前面补0
            if len(hex_str) == 1:
                hex_str = "0" + hex_str
            encrypted += hex_str
        
        return encrypted
    
    def get_v46ip(self):
        """
        从用户信息页获取v46ip（优先 lgn，失败时回退 wlgn）
        :return: v46ip字符串
        """
        urls = (
            ('https://wlgn.bjut.edu.cn/a79.htm', 'https://lgn.bjut.edu.cn/a79.htm')
            if self.network_type == 'wireless'
            else ('https://lgn.bjut.edu.cn/a79.htm', 'https://wlgn.bjut.edu.cn/a79.htm')
        )
        last_err = None
        for url in urls:
            try:
                response = self.session.get(url, timeout=10)
                response.raise_for_status()

                # 查找v46ip参数
                pattern = r"v46ip='([^']+)'"
                match = re.search(pattern, response.text)

                if match:
                    v46ip = match.group(1)
                    print(f"获取到v46ip: {v46ip}")
                    return v46ip
            except requests.RequestException as e:
                last_err = e

        if last_err is not None:
            print(f"获取v46ip失败: {last_err}")
        else:
            print("未找到v46ip参数")
        return None

    @staticmethod
    def _redact_sensitive(text):
        """脱敏日志中的密码参数，避免写入日志文件。"""
        return re.sub(r'((?:upass|user_password)=)[^&\s\'"]+', r'\1******', str(text))

    def build_login_request(self, v46ip=None, network_type=None):
        """
        根据网络类型构建登录请求
        :param v46ip: IP地址（有线网必填，无线网 wlgn 入口不强依赖）
        :param network_type: 指定网络类型，默认使用 self.network_type
        :return: (login_url, params, headers)
        """
        net_type = self.normalize_network_type(network_type) if network_type else self.network_type

        if net_type == 'wired':
            encrypted_username = self.enc_pwd(self.username)
            encrypted_password = self.enc_pwd(self.password)
            encrypted_ip = self.enc_pwd(v46ip or '')
            login_url = "http://lgn.bjut.edu.cn:801/eportal/portal/login"
            params = [
                ('callback', '726427262623'),
                ('login_method', '27'),
                ('user_account', encrypted_username),
                ('user_password', encrypted_password),
                ('wlan_user_ip', encrypted_ip),
                ('wlan_user_ipv6', ''),
                ('wlan_user_mac', self.enc_pwd('000000000000')),
                ('wlan_vlan_id', '26'),
                ('wlan_ac_ip', ''),
                ('wlan_ac_name', ''),
                ('authex_enable', ''),
                ('jsVersion', '2238243824'),
                ('login_ip_type', '26'),
                ('terminal_type', '27'),
                ('lang', '6c7e3b7578'),
                ('program_index', '79225954737327212323222f212e2723'),
                ('page_index', '755e577b7c4e27212323222f212e2320'),
                ('encrypt', '1'),
                ('v', '7140'),
                ('lang', 'zh'),
            ]
            headers = {
                'Accept': '*/*',
                'Accept-Encoding': 'gzip, deflate, br',
                'Cache-Control': 'no-cache',
                'Connection': 'keep-alive',
                'Host': 'lgn.bjut.edu.cn:801',
                'Referer': 'http://lgn.bjut.edu.cn/',
            }
        else:
            login_url = "https://wlgn.bjut.edu.cn/drcom/login"
            params = [
                ('callback', 'dr1003'),
                ('DDDDD', self.username),
                ('upass', self.password),
                ('0MKKey', '123456'),
                ('R1', '0'),
                ('R2', ''),
                ('R3', '0'),
                ('R6', '0'),
                ('para', '00'),
                ('v6ip', ''),
                ('terminal_type', '1'),
                ('lang', 'zh-cn'),
                ('jsVersion', '4.1'),
                ('v', str(random.randint(1000, 9999))),
                ('lang', 'zh'),
            ]
            headers = {
                'Accept': '*/*',
                'Accept-Encoding': 'gzip, deflate, br',
                'Cache-Control': 'no-cache',
                'Connection': 'keep-alive',
                'Host': 'wlgn.bjut.edu.cn',
                'Referer': 'https://wlgn.bjut.edu.cn/',
            }

        return login_url, params, headers
    
    def _send_login_request(self, v46ip, net_type):
        """
        向指定认证入口发送登录请求。
        :return: (succeeded: bool, network_error: bool)
        """
        if net_type == 'wired' and not v46ip:
            print("有线网登录缺少 v46ip，跳过有线入口")
            return False, True

        login_url, params, headers = self.build_login_request(v46ip, network_type=net_type)
        try:
            print(f"正在尝试登录{('有线网' if net_type == 'wired' else '无线网')}...")
            response = self.session.get(login_url, params=params, headers=headers, timeout=10)
            response.raise_for_status()

            response_text = response.text
            print(f"登录响应: {response_text}")

            if ("Portal协议认证成功" in response_text
                    or re.search(r'"result"\s*:\s*1\b', response_text)):
                print("✅ 校园网登录成功！")
                return True, False
            else:
                print("❌ 校园网登录失败")
                return False, False
        except requests.RequestException as e:
            print(f"登录请求失败: {self._redact_sensitive(e)}")
            return False, True

    def login(self, v46ip=None):
        """
        执行登录操作
        :param v46ip: IP地址，如果为None则自动获取
        :return: 登录是否成功
        """
        if v46ip is None:
            v46ip = self.get_v46ip()

        if self.auto_detect:
            detected, detail = self.detect_network_type(v46ip=v46ip)
            self.network_type = detected
            print(f"自动识别网络类型: {('有线网' if detected == 'wired' else '无线网')} [{detail}]")

        if self.network_type == 'wired' and v46ip is None:
            if not self.auto_detect:
                print("无法获取v46ip，登录失败")
                return False

        ok, net_err = self._send_login_request(v46ip, self.network_type)
        if ok:
            return True

        # 自动模式下若首选认证入口连接失败/超时，自动回退另一个入口再试一次
        if self.auto_detect and net_err:
            alt_type = 'wireless' if self.network_type == 'wired' else 'wired'
            if alt_type == 'wired' and not v46ip:
                return False
            print(f"首选入口不可达，自动回退尝试{('有线网' if alt_type == 'wired' else '无线网')}...")
            ok, _ = self._send_login_request(v46ip, alt_type)
            if ok:
                self.network_type = alt_type
                return True

        return False
    
    def _portal_hosts_order(self):
        """返回校内状态探测门户主机顺序（优先复用上次可用主机以保持长连接）。"""
        if self._preferred_portal == 'lgn.bjut.edu.cn':
            return ('lgn.bjut.edu.cn', 'wlgn.bjut.edu.cn')
        if self._preferred_portal == 'wlgn.bjut.edu.cn':
            return ('wlgn.bjut.edu.cn', 'lgn.bjut.edu.cn')
        if not self.auto_detect and self.network_type == 'wired':
            return ('lgn.bjut.edu.cn', 'wlgn.bjut.edu.cn')
        return ('wlgn.bjut.edu.cn', 'lgn.bjut.edu.cn')

    @staticmethod
    def _parse_chkstatus_response(text):
        """解析 Dr.COM chkstatus JSONP/JSON 响应，返回 dict 或 None。"""
        if not text:
            return None
        s = text.strip()
        m = re.search(r'\{.*\}', s, re.S)
        if not m:
            return None
        try:
            data = json.loads(m.group(0))
        except (ValueError, TypeError):
            return None
        if not isinstance(data, dict) or 'result' not in data:
            return None
        return data

    def check_campus_status(self, timeout=3):
        """
        通过校内免流 Dr.COM 状态接口探测校园网认证状态（0 外网计费流量）。
        :return: (state, v46ip, portal_host)
            - state: 'online'（已认证在线）/ 'offline'（在校内但未认证）/ 'unreachable'（不在校内或门户不可达）
            - v46ip: 门户返回的本机 IPv4/v46ip（可能为 None）
            - portal_host: 响应的校内门户主机名（可能为 None）
        """
        for host in self._portal_hosts_order():
            url = f"http://{host}/drcom/chkstatus"
            try:
                r = self.session.get(
                    url,
                    params={'callback': 'dr1002'},
                    timeout=timeout,
                    proxies={'http': None, 'https': None},
                )
                if r.status_code != 200:
                    continue
                data = self._parse_chkstatus_response(r.text)
                if data is None:
                    continue
                self._preferred_portal = host
                v46ip = str(data.get('v46ip') or '').strip() or None
                is_online = str(data.get('result')).strip() == '1'
                return ('online' if is_online else 'offline'), v46ip, host
            except requests.RequestException:
                continue
        return 'unreachable', None, None

    def check_network_status(self, allow_external_fallback=True):
        """
        检查是否已真正连上互联网（优先走校内免流 chkstatus 实现 0 外网流量探测）。
        :param allow_external_fallback: 校内门户不可达时是否允许极简外网 204 探测兜底
        :return: 是否已连接到互联网
        """
        campus_state, _, _ = self.check_campus_status(timeout=3)
        if campus_state == 'online':
            return True
        if campus_state == 'offline':
            return False
        if not allow_external_fallback:
            return False

        # 校内门户不可达（例如离开校园网）时，使用极简外网 204/69B 探测兜底
        # 1) 小米 204 接口：响应体 0 字节，排除被劫持成 200 门户页的情况
        try:
            r = self.session.get(
                'http://connect.rom.miui.com/generate_204',
                timeout=3,
                proxies={'http': None, 'https': None},
                allow_redirects=False,
            )
            if r.status_code == 204:
                return True
        except Exception:
            pass
        # 2) Apple 强制门户探测：响应体 69 字节，返回 Success 才算真正在线
        try:
            r = self.session.get(
                'http://captive.apple.com/hotspot-detect.html',
                timeout=3,
                proxies={'http': None, 'https': None},
                allow_redirects=False,
            )
            if r.status_code == 200 and 'Success' in r.text:
                return True
        except Exception:
            pass
        return False

    def close_captive_window(self):
        """
        关闭 macOS 强制门户自动弹出的登录窗口(Captive Network Assistant)。
        该窗口会抢占认证流程，导致脚本无法正常登录，因此登录前后主动关掉它。
        """
        if sys.platform != 'darwin':
            return
        try:
            subprocess.run(['/usr/bin/pkill', '-f', 'Captive Network Assistant'],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
        except Exception:
            pass

    def auto_login(self, force=False):
        """
        自动登录主函数
        :param force: 为 True 时跳过联网检测，直接执行登录
        """
        # 先关掉可能弹出的强制门户登录窗口，避免它抢占认证流程
        self.close_captive_window()

        if not force:
            print("🔍 检查网络状态...")
            if self.check_network_status():
                print("✅ 网络已连接，无需登录")
                return True
        else:
            print("⚡ 已启用强制重连，跳过外网探测...")

        print("🔐 开始自动登录校园网...")

        # 尝试登录
        success = self.login()

        # 登录后再次关闭门户窗口（如被系统重新拉起）
        self.close_captive_window()

        if success:
            # 等待几秒后再次检查网络状态
            time.sleep(3)
            if self.check_network_status():
                print("🌐 网络连接验证成功！")
                return True
            else:
                print("⚠️ 登录成功但网络仍不可用，请检查网络设置")
                return False
        else:
            print("❌ 自动登录失败")
            return False

def main():
    """
    主函数
    """
    ensure_utf8_stdio()
    print("=" * 50)
    print("    北京工业大学校园网自动连接工具")
    print("=" * 50)
    
    # 获取用户输入
    username = input("请输入学号: ").strip()
    password = input("请输入密码: ").strip()
    network_type = input("请输入网络类型（wireless/wired，默认wireless）: ").strip() or 'wireless'
    
    if not username or not password:
        print("❌ 学号和密码不能为空")
        return
    
    # 创建登录实例
    auto_login = BJUTAutoLogin(username, password, network_type=network_type)
    
    # 执行自动登录
    auto_login.auto_login()

if __name__ == "__main__":
    main()
