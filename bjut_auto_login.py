#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
北京工业大学校园网自动连接工具
"""

import requests
import re
import json
import sys
import time
import subprocess
from urllib.parse import quote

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
        if 'wi-fi' in low or 'wifi' in low or 'airport' in low or 'wireless' in low:
            return 'wireless'
        if 'bridge' in low:
            return None
        if 'ethernet' in low or 'lan' in low or 'usb' in low or 'thunderbolt' in low:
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

    def detect_network_type(self, v46ip=None):
        """
        自动判断当前走有线还是无线（macOS 优先按 v46ip 对应网卡，其次路由/主接口）。
        :return: (network_type, detail_str)
        """
        if sys.platform != 'darwin':
            return self.fallback_network_type, f"非 macOS，使用回退配置({self.fallback_network_type})"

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
        从用户信息页获取v46ip
        :return: v46ip字符串
        """
        try:
            response = self.session.get('https://lgn.bjut.edu.cn/a79.htm', timeout=10)
            response.raise_for_status()
            
            # 查找v46ip参数
            pattern = r"v46ip='([^']+)'"
            match = re.search(pattern, response.text)
            
            if match:
                v46ip = match.group(1)
                print(f"获取到v46ip: {v46ip}")
                return v46ip
            else:
                print("未找到v46ip参数")
                return None
                
        except requests.RequestException as e:
            print(f"获取v46ip失败: {e}")
            return None

    def build_login_request(self, v46ip, network_type=None):
        """
        根据网络类型构建登录请求
        :param v46ip: IP地址
        :param network_type: 指定网络类型，默认使用 self.network_type
        :return: (login_url, params, headers)
        """
        net_type = self.normalize_network_type(network_type) if network_type else self.network_type
        encrypted_username = self.enc_pwd(self.username)
        encrypted_password = self.enc_pwd(self.password)
        encrypted_ip = self.enc_pwd(v46ip)

        if net_type == 'wired':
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
            login_url = "https://lgn.bjut.edu.cn:802/eportal/portal/login"
            params = [
                ('callback', '726427262623'),
                ('login_method', '27'),
                ('user_account', encrypted_username),
                ('user_password', encrypted_password),
                ('wlan_user_ip', encrypted_ip),
                ('wlan_user_ipv6', ''),
                ('wlan_user_mac', ''),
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
                ('v', '7207'),
            ]
            headers = {
                'Accept': '*/*',
                'Accept-Encoding': 'gzip, deflate, br',
                'Cache-Control': 'no-cache',
                'Connection': 'keep-alive',
                'Host': 'lgn.bjut.edu.cn:802',
                'Referer': 'https://lgn.bjut.edu.cn/',
            }

        return login_url, params, headers
    
    def _send_login_request(self, v46ip, net_type):
        """
        向指定认证入口发送登录请求。
        :return: (succeeded: bool, network_error: bool)
        """
        login_url, params, headers = self.build_login_request(v46ip, network_type=net_type)
        try:
            print(f"正在尝试登录{('有线网' if net_type == 'wired' else '无线网')}...")
            response = self.session.get(login_url, params=params, headers=headers, timeout=10)
            response.raise_for_status()

            response_text = response.text
            print(f"登录响应: {response_text}")

            if "Portal协议认证成功" in response_text or '"result":1' in response_text:
                print("✅ 校园网登录成功！")
                return True, False
            else:
                print("❌ 校园网登录失败")
                return False, False
        except requests.RequestException as e:
            print(f"登录请求失败: {e}")
            return False, True

    def login(self, v46ip=None):
        """
        执行登录操作
        :param v46ip: IP地址，如果为None则自动获取
        :return: 登录是否成功
        """
        if v46ip is None:
            v46ip = self.get_v46ip()
            if v46ip is None:
                print("无法获取v46ip，登录失败")
                return False

        if self.auto_detect:
            detected, detail = self.detect_network_type(v46ip=v46ip)
            self.network_type = detected
            print(f"自动识别网络类型: {('有线网' if detected == 'wired' else '无线网')} [{detail}]")

        ok, net_err = self._send_login_request(v46ip, self.network_type)
        if ok:
            return True

        # 自动模式下若首选认证入口连接失败/超时，自动回退另一个入口再试一次
        if self.auto_detect and net_err:
            alt_type = 'wireless' if self.network_type == 'wired' else 'wired'
            print(f"首选入口不可达，自动回退尝试{('有线网' if alt_type == 'wired' else '无线网')}...")
            ok, _ = self._send_login_request(v46ip, alt_type)
            if ok:
                self.network_type = alt_type
                return True

        return False
    
    def check_network_status(self):
        """
        检查是否已真正连上互联网（能正确识别强制门户 captive portal）
        :return: 是否已连接到互联网
        """
        s = requests.Session()
        s.trust_env = False          # 忽略 HTTP_PROXY / HTTPS_PROXY / 系统代理
        s.proxies = {}
        # 1) Apple 官方强制门户探测：只有返回 Success 才算真正在线。
        #    如果被校园网门户劫持，返回的是门户页面（不含 Success），判定为未联网。
        try:
            r = s.get('http://captive.apple.com/hotspot-detect.html',
                      timeout=3, proxies={'http': None, 'https': None})
            if r.status_code == 200 and 'Success' in r.text:
                return True
        except Exception:
            pass
        # 2) 备用：直连百度，必须是 200 且内容确实是百度（排除门户劫持页）
        try:
            r = s.get('http://www.baidu.com', timeout=3,
                      proxies={'http': None, 'https': None}, allow_redirects=False)
            if r.status_code == 200 and 'baidu' in r.text.lower():
                return True
        except Exception:
            pass
        return False

    def close_captive_window(self):
        """
        关闭 macOS 强制门户自动弹出的登录窗口(Captive Network Assistant)。
        该窗口会抢占认证流程，导致脚本无法正常登录，因此登录前后主动关掉它。
        """
        try:
            subprocess.run(['/usr/bin/pkill', '-f', 'Captive Network Assistant'],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
        except Exception:
            pass

    def auto_login(self):
        """
        自动登录主函数
        """
        print("🔍 检查网络状态...")

        # 先关掉可能弹出的强制门户登录窗口，避免它抢占认证流程
        self.close_captive_window()

        if self.check_network_status():
            print("✅ 网络已连接，无需登录")
            return True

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
