# 校园网自动登录 — 跨平台部署与运维说明（Windows / macOS / Linux）

本文档介绍如何在 **Windows（计划任务）**、**macOS（`launchd`）** 与 **Linux（`systemd` / `cron`）** 上部署后台断网自动重连，以及额度计算、代理绕过等实现细节。

---

## 一、Windows 部署（Task Scheduler 计划任务）

### 1. 环境初始化

在 PowerShell 中进入仓库目录：

```powershell
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt

# 添加校园网默认账号
.\.venv\Scripts\python bjut.py add
```

如需在任意终端直接使用 `bjut` 与 `autologin` 命令，可将仓库下的 `bin` 目录添加到当前用户的 `Path` 环境变量：

```powershell
$binDir = (Resolve-Path .\bin).Path
$userPath = [Environment]::GetEnvironmentVariable("Path", "User")
if ($userPath -notlike "*$binDir*") {
    [Environment]::SetEnvironmentVariable("Path", "$userPath;$binDir", "User")
}
```

### 2. 注册后台自动重连计划任务

无需管理员权限即可在当前用户下创建定时任务 `BJUT-AutoLogin`：

```powershell
# 默认每 10 分钟探测一次，并在用户登录系统 15 秒后自动执行一次
powershell -ExecutionPolicy Bypass -File .\setup_task_windows.ps1 setup

# 自定义探测间隔（例如每 5 分钟）
powershell -ExecutionPolicy Bypass -File .\setup_task_windows.ps1 setup -IntervalMinutes 5
```

说明：
- 已默认开启 **`AllowStartIfOnBatteries`** 与 **`DontStopIfGoingOnBatteries`**，笔记本在不插电源使用电池时同样会自动重连。
- 后台任务以 `-WindowStyle Hidden -NonInteractive` 调用 `run.ps1 -Quiet`，日志写入仓库目录下的 `autologin.log`。
- `run.ps1` 内置基于进程 PID 的 `.run.lock` 互斥锁，若前一次未结束则跳过，若上次异常退出遗留陈旧锁会自动清理。

### 3. Windows 常用运维命令

```powershell
.\setup_task_windows.ps1 test     # 在当前终端交互式跑一次探测与登录
.\setup_task_windows.ps1 status   # 查看计划任务状态、上次结果与下次运行时间
.\setup_task_windows.ps1 run      # 立即后台触发一次计划任务
.\setup_task_windows.ps1 logs     # 查看 autologin.log 末尾 40 行
.\setup_task_windows.ps1 remove   # 删除计划任务
```

---

## 二、macOS 部署（`launchd`）

### 1. 推荐目录与环境

- 推荐运行目录：`~/Library/Application Support/bjut-autologin/`
  （原因：macOS TCC 禁止 `launchd` 任务读取 `~/Documents` 等受保护目录，会导致 `Operation not permitted`；可执行文件与 `.venv` 建议放在 `Application Support` 下。）
- 初始化虚拟环境并编译验证码识别组件（用于 `bjut quota`）：
  ```bash
  python3 -m venv .venv
  ./.venv/bin/pip install -r requirements.txt
  swiftc -O captcha_ocr.swift -o captcha_ocr
  chmod +x run.sh bin/bjut bin/autologin
  ln -sf "$PWD/bin/bjut" ~/bin/bjut
  ln -sf "$PWD/bin/autologin" ~/bin/autologin
  ```

### 2. LaunchAgent 定时探测

创建 `~/Library/LaunchAgents/local.autologin.bjut.plist`（`StartInterval = 600` 每 10 分钟探测一次，`RunAtLoad = true` 登录即运行）：

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>local.autologin.bjut</string>
    <key>ProgramArguments</key>
    <array>
        <string>/bin/bash</string>
        <string>/Users/你的用户名/Library/Application Support/bjut-autologin/run.sh</string>
        <string>-q</string>
    </array>
    <key>RunAtLoad</key>
    <true/>
    <key>StartInterval</key>
    <integer>600</integer>
</dict>
</plist>
```

常用运维命令：

```bash
# 加载并启用任务
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/local.autologin.bjut.plist
# 查看任务状态
launchctl print gui/$(id -u)/local.autologin.bjut
# 立即手动触发一次
launchctl kickstart -k gui/$(id -u)/local.autologin.bjut
# 查看日志
tail -f "$HOME/Library/Application Support/bjut-autologin/launchd.log"
# 停止/卸载
launchctl bootout gui/$(id -u) local.autologin.bjut
```

### 3. macOS 禁止强制门户自动弹窗

macOS 默认在检测到校园网门户时弹出 `Captive Network Assistant`，弹窗关闭前会把网卡置于隔离态（导致 DNS/路由不可用、`autologin` 失败）。可全局关闭：

```bash
sudo defaults write /Library/Preferences/SystemConfiguration/com.apple.captive.control Active -boolean false
```

如需恢复（例如外出连接酒店/机场 Wi-Fi）：

```bash
sudo defaults delete /Library/Preferences/SystemConfiguration/com.apple.captive.control Active
```

---

## 三、Linux 部署（`systemd --user` 或 `cron`）

### 方案 A：使用 `setup_cron.sh`（快速配置）

```bash
chmod +x setup_cron.sh run.sh
./setup_cron.sh setup
```

### 方案 B：使用 `systemd --user` Timer

1. 创建 `~/.config/systemd/user/bjut-autologin.service`：
   ```ini
   [Unit]
   Description=BJUT Campus Network Auto-Login
   After=network-online.target

   [Service]
   Type=oneshot
   ExecStart=/bin/bash %h/bjut-autologin/run.sh -q
   ```

2. 创建 `~/.config/systemd/user/bjut-autologin.timer`：
   ```ini
   [Unit]
   Description=Run BJUT Campus Network Auto-Login every 10 minutes

   [Timer]
   OnBootSec=30s
   OnUnitActiveSec=10m
   Persistent=true

   [Install]
   WantedBy=timers.target
   ```

3. 启用并启动定时器：
   ```bash
   systemctl --user daemon-reload
   systemctl --user enable --now bjut-autologin.timer
   systemctl --user list-timers bjut-autologin.timer
   ```

---

## 四、技术细节说明

### 1. 账号与有线/无线自动识别

- 多账号库默认位于 `~/.config/bjut/accounts.json`（权限 `0600`），可通过 `BJUT_CONFIG_DIR` 覆盖。首次运行会自动迁移 `config.py` / `config.local.py` 中的配置。
- 登录时默认开启 `network_type="auto"`：
  - **macOS**：通过 `networksetup -listallhardwareports`、`ifconfig` 与路由表匹配持有 `v46ip` 的物理网卡。
  - **Windows**：通过 `Get-NetIPAddress` + `Get-NetAdapter`（回退 `ipconfig`）匹配持有 `v46ip` 的非虚拟物理网卡（自动排除 WSL / Hyper-V / WireGuard / TUN 等虚拟网卡）。
  - **Linux**：通过 `ip -4 -o addr`、`ip route` 与 `/sys/class/net/<iface>/wireless` 判断物理有线/无线接口。
  - 当首选认证入口（有线 `lgn.bjut.edu.cn:801` / 无线 `wlgn.bjut.edu.cn/drcom/login`）连接超时或不可达时，自动回退尝试另一入口。
- 如需强制指定网络类型，可设置环境变量 `BJUT_NETWORK_TYPE=wired` 或 `BJUT_NETWORK_TYPE=wireless`，或使用 `bjut login -t wireless`。

### 2. 额度数据来源与换算公式

`bjut quota` 登录 `https://jfself.bjut.edu.cn`（Dr.COM 自助服务），抓取：
- `/Self/dashboard` —— 已用流量、可用流量、账户余额、套餐信息
- `/Self/service/consumeProtect` —— 本周期消费限额（`999999` 或 `0` 表示不限制）
- `/Self/dashboard/getOnlineList` —— 当前在线会话列表（IP、MAC、上下行流量、在线时长、终端类型），对比 `userGroup.ipMaxCount`（通常为 3 台）并在达到上限时告警。

```text
真实可用额度 = 可用流量 + min(消费保护限额, 账户余额) / 单价
单价 = userGroup.flowRate = 0.001 元/MB（即 0.1 分/MB）
（消费保护未设置时，可透支上限等于账户余额）
```

### 3. 代理绕过机制（重要）

校园网门户属于内网地址，认证与外网探活请求必须直连，已做三层保障：

1. `BJUTAutoLogin` 与 `quota` 的 `requests.Session` 均设置 `trust_env = False` 与 `proxies = {}`，忽略环境变量代理与系统级代理。
2. `check_network_status()` 使用独立直连 Session 请求 Captive Portal 探针，防止本地代理返回假阳性或劫持响应。
3. `run.sh`、`run.ps1`、`bin/bjut`、`bin/bjut.cmd` 在启动前清空 `HTTP_PROXY` / `HTTPS_PROXY` / `ALL_PROXY` 并注入 `NO_PROXY=*`。
