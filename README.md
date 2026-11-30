# 校园网自动登录脚本

这是一个用于北京工业大学校园网自动登录的Python脚本，支持定时执行和开机自启动。

## 功能特性

- 🔄 自动获取校园网登录所需的IP地址
- 🔐 支持加密登录（基于原始JavaScript加密算法的Python实现）
- 📊 智能网络状态检测，避免重复登录
- 📝 详细的日志记录
- ⏰ 支持CRON定时任务
- 🚀 开机自动执行
- ⚙️ 灵活的配置文件

## 文件结构

```
autologin/
├── main.py           # 主登录脚本
├── config.py         # 配置文件
├── setup_cron.sh     # CRON任务设置脚本
└── README.md         # 说明文档
```

## 快速开始

### 1. 配置登录信息

编辑 `config.py` 文件，填写您的校园网登录信息：

```python
CAMPUS_LOGIN_CONFIG = {
    'username': '您的学号',      # 填写您的学号
    'password': '您的密码',      # 填写您的校园网密码
    # 其他配置通常不需要修改
}
```

### 2. 测试脚本

在设置定时任务之前，建议先测试脚本是否正常工作：

```bash
# 直接运行脚本
python3 main.py

# 或使用设置脚本测试
./setup_cron.sh test
```

### 3. 设置自动任务

使用提供的设置脚本来配置CRON任务：

```bash
# 设置自动登录任务
./setup_cron.sh setup

# 查看当前任务
./setup_cron.sh show

# 删除任务
./setup_cron.sh remove
```

## 详细说明

### 主要组件

#### main.py
主登录脚本，包含以下功能：
- `CampusNetworkLogin` 类：核心登录逻辑
- `get_v46ip()`: 从校园网页面提取IP地址
- `encrypt_data()`: 数据加密功能
- `login()`: 执行登录操作
- `check_network()`: 网络状态检测

#### config.py
配置文件，包含：
- 登录账号密码配置
- 日志配置
- 网络检测配置
- 登录请求配置
- 加密配置

#### setup_cron.sh
CRON任务管理脚本，支持：
- 自动设置定时任务（每5分钟检查一次）
- 设置开机自启动（开机后30秒执行）
- 任务管理（查看、删除）
- 脚本测试

### 工作原理

1. **IP获取**: 访问 `lgn.bjut.edu.cn/a79.htm` 页面，使用正则表达式提取 `v46ip` 参数
2. **参数加密**: 使用简化的XOR加密算法对登录参数进行加密
3. **登录请求**: 构建完整的登录URL并发送GET请求
4. **状态检测**: 通过访问外网来判断是否已经联网
5. **日志记录**: 记录所有操作和错误信息

### 定时任务说明

设置的CRON任务包括：

```bash
# 每5分钟检查一次网络状态，如需要则自动登录
*/5 * * * * /usr/bin/python3 /path/to/main.py

# 开机后30秒自动执行一次登录
@reboot sleep 30 && /usr/bin/python3 /path/to/main.py
```

### 日志文件

- 默认日志位置：`/var/log/autologin.log`
- 如果无权限写入系统日志目录，会自动使用当前目录的 `autologin.log`
- CRON任务日志：`/tmp/autologin_cron.log` 和 `/tmp/autologin_boot.log`

## 配置选项

### 登录配置

```python
CAMPUS_LOGIN_CONFIG = {
    'username': '',              # 用户名（必填）
    'password': '',              # 密码（必填）
    'login_method': '1',         # 登录方式
    'wlan_vlan_id': '0',        # VLAN ID
    'login_ip_type': '1',       # IP类型
    'terminal_type': '1',       # 终端类型
}
```

### 日志配置

```python
LOG_CONFIG = {
    'log_file': '/var/log/autologin.log',  # 日志文件路径
    'log_level': 'INFO',                   # 日志级别
    'console_output': True,                # 是否输出到控制台
}
```

### 网络检测配置

```python
NETWORK_CHECK_CONFIG = {
    'test_urls': [                         # 用于测试网络的URL列表
        'http://www.baidu.com',
        'http://www.qq.com',
        'http://114.114.114.114'
    ],
    'timeout': 5,                          # 网络检测超时时间
}
```

## 故障排除

### 常见问题

1. **脚本无法执行**
   - 检查Python3是否已安装：`python3 --version`
   - 检查脚本权限：`ls -la main.py`

2. **登录失败**
   - 检查用户名密码是否正确
   - 检查网络连接
   - 查看日志文件了解详细错误信息

3. **CRON任务不工作**
   - 检查CRON服务是否运行：`systemctl status cron`
   - 查看CRON日志：`tail -f /tmp/autologin_cron.log`
   - 检查脚本路径是否正确

4. **权限问题**
   - 如果无法写入 `/var/log/`，脚本会自动使用当前目录
   - 确保脚本有执行权限：`chmod +x setup_cron.sh`

### 调试模式

修改 `config.py` 中的日志级别为 `DEBUG` 以获取更详细的信息：

```python
LOG_CONFIG = {
    'log_level': 'DEBUG',
    # ...
}
```

## 安全注意事项

- 配置文件包含敏感信息，请妥善保管
- 建议设置适当的文件权限：`chmod 600 config.py`
- 定期检查日志文件，及时发现异常

## 系统要求

- Python 3.6+
- requests 库
- Linux/Unix 系统（支持CRON）
- 网络连接

## 许可证

本项目仅供学习和个人使用，请遵守学校网络使用规定。