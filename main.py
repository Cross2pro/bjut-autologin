#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
校园网自动登录脚本
用于北京工业大学校园网自动登录
"""

import re
import requests
import random
import logging
import sys
import os
from urllib.parse import quote
from config import CAMPUS_LOGIN_CONFIG, LOG_CONFIG, NETWORK_CHECK_CONFIG, LOGIN_CONFIG, ENCRYPTION_CONFIG

# 配置日志
log_handlers = []
if LOG_CONFIG['console_output']:
    log_handlers.append(logging.StreamHandler())

if LOG_CONFIG['log_file']:
    try:
        log_handlers.append(logging.FileHandler(LOG_CONFIG['log_file']))
    except PermissionError:
        # 如果无权限写入系统日志目录，使用当前目录
        fallback_log = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'autologin.log')
        log_handlers.append(logging.FileHandler(fallback_log))
        print(f"警告: 无权限写入 {LOG_CONFIG['log_file']}，使用 {fallback_log}")

logging.basicConfig(
    level=getattr(logging, LOG_CONFIG['log_level']),
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=log_handlers
)
logger = logging.getLogger(__name__)

class BJUTAutoLogin:
    def __init__(self):
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': LOGIN_CONFIG['user_agent']
        })
        
        # 加密相关参数
        self.secret_key = ENCRYPTION_CONFIG['default_key']
        
    def get_v46ip(self):
        """
        从指定网页提取v46ip参数
        """
        try:
            url = LOGIN_CONFIG['ip_url']
            response = self.session.get(url, timeout=LOGIN_CONFIG['timeout'])
            response.raise_for_status()
            
            # 使用正则表达式提取v46ip
            pattern = r"v46ip='([^']+)'"
            match = re.search(pattern, response.text)
            
            if match:
                v46ip = match.group(1)
                logger.info(f"成功提取到v46ip: {v46ip}")
                return v46ip
            else:
                logger.error("未能从页面中提取到v46ip")
                return None
                
        except Exception as e:
            logger.error(f"获取v46ip时发生错误: {e}")
            return None
    
    def enc_pwd(self, data, key):
        """
        基于JavaScript enc_pwd函数的Python实现
        与原始JavaScript代码完全一致的加密算法
        """
        try:
            # 对应JavaScript中的passOut=""
            pass_out = ""
            
            # 对应JavaScript中的类型检查
            if not data or data == '':
                return pass_out
            
            # 对应JavaScript中的长度检查
            data_len = len(data)
            if data_len > 512:
                return "-1"
            
            # 对应JavaScript中的加密循环
            for i in range(data_len):
                # 对应JavaScript中的charCodeAt(i)^key
                ch = ord(data[i]) ^ key
                # 对应JavaScript中的toString(16)
                str_hex = hex(ch)[2:]  # 去掉'0x'前缀，等同于toString(16)
                # 对应JavaScript中的长度补零逻辑
                if len(str_hex) == 1:
                    str_hex = "0" + str_hex
                pass_out += str_hex
            
            return pass_out
        except Exception as e:
            logger.error(f"加密过程中发生错误: {e}")
            return str(data)
    
    def get_random(self):
        """
        生成随机数
        """
        return random.randint(500, 10500)
    
    def getkey(self, ip):
        """
        基于JavaScript getkey函数的Python实现
        与原始JavaScript代码完全一致的密钥生成算法
        """
        try:
            # 对应JavaScript中的类型检查
            if not ip or ip == '':
                return ""
            
            # 对应JavaScript中的ret=0
            ret = 0
            
            # 对应JavaScript中的len=ip.length
            ip_len = len(ip)
            
            # 对应JavaScript中的循环: for(var i=0;i<len;i++) ret^=ip.charCodeAt(i);
            for i in range(ip_len):
                ret ^= ord(ip[i])
            
            return ret
        except Exception as e:
            logging.error(f"密钥生成失败: {e}")
            return 0
    
    def encrypt_params(self, params, ip):
        """
        加密登录参数
        """
        try:
            # 使用getkey函数生成密钥
            key = self.getkey(ip) if ip else 0
            
            encrypted_params = {}
            for key_name, value in params.items():
                if key_name not in ['callback', 'v', 'lang', 'encrypt']:
                    encrypted_params[key_name] = self.enc_pwd(str(value), key)
                else:
                    encrypted_params[key_name] = value
            
            encrypted_params['encrypt'] = '1'
            return encrypted_params
            
        except Exception as e:
            logging.error(f"参数加密时发生错误: {e}")
            return params
    
    def build_login_url(self, v46ip):
        """
        构建登录URL
        """
        try:
            # 基础参数
            params = {
                 'callback': f'dr{self.get_random()}',
                 'login_method': CAMPUS_LOGIN_CONFIG['login_method'],
                 'user_account': CAMPUS_LOGIN_CONFIG['username'],
                 'user_password': CAMPUS_LOGIN_CONFIG['password'],
                 'wlan_user_ip': v46ip,
                 'wlan_user_ipv6': '',
                 'wlan_user_mac': '',
                 'wlan_vlan_id': CAMPUS_LOGIN_CONFIG['wlan_vlan_id'],
                 'wlan_ac_ip': '',
                 'wlan_ac_name': '',
                 'authex_enable': '',
                 'jsVersion': '4.X',
                 'login_ip_type': CAMPUS_LOGIN_CONFIG['login_ip_type'],
                 'terminal_type': CAMPUS_LOGIN_CONFIG['terminal_type'],
                 'program_index': '',
                 'page_index': '',
                 'v': str(self.get_random()),
                 'lang': 'zh'
             }
            
            # 加密参数
            encrypted_params = self.encrypt_params(params, v46ip)
            
            # 构建URL
            base_url = LOGIN_CONFIG['login_url']
            param_string = '&'.join([f"{k}={quote(str(v))}" for k, v in encrypted_params.items()])
            
            full_url = f"{base_url}?{param_string}"
            return full_url
            
        except Exception as e:
            logger.error(f"构建登录URL时发生错误: {e}")
            return None
    
    def login(self, username=None, password=None):
        """
        执行自动登录
        """
        try:
            logger.info("开始执行自动登录...")
            
            # 1. 获取v46ip
            v46ip = self.get_v46ip()
            if not v46ip:
                logger.error("无法获取v46ip，登录失败")
                return False
            
            # 2. 构建登录URL
            login_url = self.build_login_url(v46ip)
            if not login_url:
                logger.error("无法构建登录URL，登录失败")
                return False
            
            # 3. 发送登录请求
            logger.info(f"发送登录请求到: {login_url[:100]}...")
            response = self.session.get(login_url, timeout=LOGIN_CONFIG['timeout'])
            response.raise_for_status()
            
            # 4. 检查登录结果
            if "success" in response.text.lower() or "成功" in response.text:
                logger.info("登录成功！")
                return True
            else:
                logger.warning(f"登录可能失败，响应内容: {response.text[:200]}")
                return False
                
        except Exception as e:
            logger.error(f"登录过程中发生错误: {e}")
            return False
    
    def check_network_status(self):
        """
        检查网络连接状态
        """
        try:
            # 尝试访问外网来检查网络状态
            test_urls = NETWORK_CHECK_CONFIG['test_urls']
            
            for url in test_urls:
                try:
                    response = self.session.get(url, timeout=NETWORK_CHECK_CONFIG['timeout'])
                    if response.status_code == 200:
                        logger.info("网络连接正常，无需登录")
                        return True
                except:
                    continue
            
            logger.info("网络连接异常，需要进行登录")
            return False
            
        except Exception as e:
            logger.error(f"检查网络状态时发生错误: {e}")
            return False

def main():
    """
    主函数
    """
    try:
        logger.info("=" * 50)
        logger.info("校园网自动登录脚本启动")
        
        # 创建登录实例
        auto_login = BJUTAutoLogin()
        
        # 检查网络状态
        if auto_login.check_network_status():
            logger.info("网络已连接，脚本退出")
            return
        
        # 执行自动登录
        success = auto_login.login()
        
        if success:
            logger.info("自动登录完成")
        else:
            logger.error("自动登录失败")
            sys.exit(1)
            
    except Exception as e:
        logger.error(f"脚本执行过程中发生错误: {e}")
        sys.exit(1)
    finally:
        logger.info("校园网自动登录脚本结束")
        logger.info("=" * 50)

if __name__ == "__main__":
    main()