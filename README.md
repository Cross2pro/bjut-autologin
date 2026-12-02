# 北工大校园网自动登录与额度查询工具 (`bjut-autologin`)

北京工业大学（BJUT）校园网命令行工具集，支持 **断网自动重连**、**有线/无线自动识别**、**强制绕过系统代理**、**多账号管理** 以及 **套餐额度与在线设备查询**，兼容 **Windows / macOS / Linux**。

## 功能特性

- **0 外网流量探活与断网即时重连**：优先请求校内免流状态接口（`/drcom/chkstatus`，0 字节外网计费流量），离开校内时以极简 `204` 探针兜底；macOS 守护进程结合原生 `SCDynamicStore` 监听网络变化与休眠唤醒，实现秒级重连。
- **有线 / 无线自动识别**：根据校园网门户分配的 `v46ip` 与本机物理网卡（macOS `networksetup`、Windows `Get-NetAdapter`/`ipconfig`、Linux `/sys/class/net`）自动识别有线 `wired`（`lgn.bjut.edu.cn:801`）或无线 `wireless`（`wlgn.bjut.edu.cn/drcom/login`），首选入口不可达时自动回退另一入口。
- **三层代理绕过**：自动忽略 `HTTP_PROXY` / `HTTPS_PROXY` / 系统代理直连内网门户，开着 Clash / Mihomo / Sing-box 等代理软件也能正常认证。
- **多账号与统一 CLI (`bjut`)**：支持添加、切换默认账号与别名，一键查询剩余流量、消费保护可透支额度及当前在线终端列表。
- **跨平台后台守护**：支持 **macOS `launchd` 零流量常驻守护**、**Windows 计划任务**、**Linux `systemd` / `cron`** 定时巡检与开机/登录自启。

---

## 快速开始

### 1. 安装依赖

要求 Python 3.8+：

```bash
# macOS / Linux
python3 -m venv .venv
./.venv/bin/pip install -r requirements.txt

# Windows (PowerShell)
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
```

> **说明**：若在 Windows 或 Linux 上需要使用 `bjut quota` / `bjut devices` 查询自助服务平台流量与在线设备，请额外安装 `.venv/bin/pip install ddddocr`（macOS 可直接使用编译好的本地 Vision 组件 `captcha_ocr`）。

### 2. 添加校园网账号

```bash
# 交互式添加账号（自动设为默认账号，保存在 ~/.config/bjut/accounts.json）
python bjut.py add

# 或一行命令指定学号、密码、别名
python bjut.py add S202500000 你的密码 主号
```

### 3. 手动测试登录与状态检查

```bash
# 查看当前联网状态、门户 v46ip 与识别到的有线/无线类型
python bjut.py status

# 检测网络并在断网时自动登录（加 -f 可跳过检测强制重连）
python bjut.py login
python bjut.py login -f
```

也可以直接运行平台包装脚本（自带防并发锁、代理环境清理与日志记录）：

```bash
# macOS / Linux
./run.sh

# Windows (PowerShell)
.\run.ps1
```

### 4. 配置后台自动重连

- **Windows（计划任务，无需管理员权限）**：
  ```powershell
  powershell -ExecutionPolicy Bypass -File .\setup_task_windows.ps1 setup
  ```
  默认注册用户级计划任务 `BJUT-AutoLogin`（登录系统 15 秒后运行 + 每 10 分钟巡检一次，电池供电同样生效）。
  常用管理命令：
  ```powershell
  .\setup_task_windows.ps1 status   # 查看任务状态与上次运行结果
  .\setup_task_windows.ps1 run      # 立即后台触发一次
  .\setup_task_windows.ps1 logs     # 查看最近运行日志
  .\setup_task_windows.ps1 remove   # 卸载计划任务
  ```

- **Linux（CRON 定时任务）**：
  ```bash
  chmod +x setup_cron.sh run.sh
  ./setup_cron.sh setup    # 设置每 5 分钟巡检 + 开机自启
  ./setup_cron.sh show     # 查看当前任务
  ./setup_cron.sh remove   # 移除任务
  ```

- **macOS（`launchd` 零流量守护进程，推荐）**：
  ```bash
  chmod +x setup_launchd_macos.sh bjut_watch.py
  ./setup_launchd_macos.sh install     # 默认每 20 秒校内 0 流量心跳 + 网络/唤醒即时重连
  ./setup_launchd_macos.sh status      # 查看守护状态与最近日志
  ./setup_launchd_macos.sh uninstall   # 卸载守护进程
  ```

- **Linux（`systemd --user`）与详细运维**：
  详见 [DEPLOY.md](DEPLOY.md)。

---

## 统一命令行工具 `bjut`

将仓库下的 `bin` 目录加入系统 `PATH`（macOS/Linux 可软链 `bin/bjut` 与 `bin/autologin` 至 `~/bin`；Windows 直接将 `<仓库路径>\bin` 加入用户环境变量 `Path`），即可在任意目录使用 `bjut` 与 `autologin`：

```bash
bjut                     # 查看帮助
bjut login [-f] [账号]   # 探测网络并在断网时自动登录（-f 强制重连）
bjut watch [--interval 20] # 运行校内 0 外网流量心跳 + 网络事件守护进程
bjut status              # 查看当前联网状态与网卡识别详情
bjut quota [账号]        # 查询套餐流量、真实可用额度与在线设备
bjut devices [账号]      # 仅查看当前在线设备列表（自动标记本机 IP）
bjut list                # 查看已保存账号列表（★ 为默认账号）
bjut add [账号]          # 添加或更新账号
bjut use <账号>          # 切换默认登录账号
bjut info [账号]         # 查看账号详情
bjut rm <账号>           # 删除账号
bjut whoami              # 显示当前默认账号
```

---

## 账号配置优先级

自动登录按以下优先级读取凭据：

1. **多账号库**（推荐）：`~/.config/bjut/accounts.json`（通过 `bjut add` / `bjut use` 管理；可通过环境变量 `BJUT_CONFIG_DIR` 自定义目录）。
2. **环境变量**：`BJUT_USERNAME`、`BJUT_PASSWORD`、`BJUT_NETWORK_TYPE`（`auto` / `wired` / `wireless`）。
3. **本地配置文件**：复制 `config.local.py.example` 为 `config.local.py` 填写 `BJUT_LOCAL_CONFIG`（已被 `.gitignore` 忽略，不会提交到 Git）。

---

## 项目结构

```text
bjut-autologin/
├── bjut.py                        # 统一命令行入口（登录/守护/状态/额度/设备/多账号管理）
├── bjut_auto_login.py             # 校园网门户认证核心实现（加密、0流量校内探活、跨平台网卡识别）
├── bjut_auto_login_with_config.py # 读取账号库/配置的自动登录入口
├── bjut_watch.py                  # 零外网流量心跳 + macOS 原生网络事件监听守护进程
├── main.py                        # 兼容入口（转发至统一自动登录流程）
├── accounts.py                    # 多账号存储层（~/.config/bjut/accounts.json）
├── quota.py                       # 自助服务系统（jfself.bjut.edu.cn）额度与设备查询
├── captcha_ocr.swift              # macOS 原生 Vision 框架验证码识别源码
├── config.py                      # 环境变量与本地配置加载器
├── config.local.py.example        # 本地配置文件模板
├── run.sh                         # macOS / Linux 单次探测重连脚本
├── run.ps1                        # Windows PowerShell 单次探测重连脚本
├── setup_launchd_macos.sh         # macOS launchd 零流量守护进程管理脚本
├── setup_cron.sh                  # Linux / Unix CRON 定时任务管理脚本
├── setup_task_windows.ps1         # Windows 计划任务管理脚本
├── bin/                           # 快捷命令包装（bjut / autologin 及其 Windows .cmd 脚本）
├── tests/                         # 离线单元测试（python -m unittest discover -s tests）
├── requirements.txt               # Python 依赖声明
└── DEPLOY.md                      # 跨平台守护进程部署与技术细节说明
```

## 运行测试

```bash
python -m unittest discover -s tests -v
```

## 安全注意事项

- 请勿将真实学号与密码直接写入受 Git 跟踪的 `config.py`；请使用 `bjut add` 或未跟踪的 `config.local.py`。
- 本项目仅供个人学习与校园网日常便捷认证使用，请遵守学校校园网管理规定。
