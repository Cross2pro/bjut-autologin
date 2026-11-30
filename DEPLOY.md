# 校园网自动登录 — 本机部署说明（macOS）

## 目录
- 推荐运行目录：`~/Library/Application Support/bjut-autologin/`
  （原因：macOS TCC 禁止 launchd 任务读取 `~/Documents`，会导致 `Operation not permitted`，
   因此可执行文件与 venv 建议放在非受保护的 Application Support 下；如需在工作目录访问，可建符号链接指向此处。）
- Python 依赖：目录内自带 `.venv`（已安装 requests），不污染系统 Python。

## 定时探测
- LaunchAgent：`~/Library/LaunchAgents/local.autologin.bjut.plist`
- 间隔：`StartInterval = 600` 秒（每 10 分钟探测一次）
- 开机/登录后自动加载并立即运行一次（`RunAtLoad = true`）
- 逻辑：探测外网（baidu/qq/114）→ 已联网则跳过；断网则调用 `bjut_auto_login_with_config.py`
  执行校园网认证登录，实现“断网自动重连”。

## 手动触发快捷指令
```bash
autologin
```
（`~/bin/autologin` 已加入 `~/.zprofile` 的 PATH；新开终端或 `source ~/.zprofile` 后可用。）

终端里手跑会**把完整探测/登录输出打到屏幕**，同时照旧写日志。实现方式：
- `run.sh` 用 `[ -t 1 ]` 判断是否在终端；是则 `python -u ... | tee -a launchd.log`，
  否则只 `>> launchd.log`。
- `python -u` 关闭缓冲，输出实时逐行出现。
- 交互运行结束时打印一行小结与日志路径，并以脚本真实返回码退出；
  后台（launchd）运行时仍恒返回 0，避免调度被标红。

## 常用运维命令
```bash
# 查看任务状态
launchctl print gui/$(id -u)/local.autologin.bjut
# 立即手动跑一次
launchctl kickstart -k gui/$(id -u)/local.autologin.bjut
# 查看日志
tail -f "$HOME/Library/Application Support/bjut-autologin/launchd.log"
# 停止/卸载
launchctl bootout gui/$(id -u) local.autologin.bjut
# 重新加载（改完 plist 后）
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/local.autologin.bjut.plist
```

## 账号与网络类型
多账号库在 `~/.config/bjut/accounts.json`（权限 0600）。首次运行会自动把 `config.py`
里的账号迁移进来并设为默认。`autologin` 优先使用这里设置的默认账号，找不到才回退到 `config.py`。

登录时默认会**自动识别当前是有线还是无线**（优先匹配 `v46ip` 所属物理网卡，其次按路由与主接口判断；
端口不通时自动回退另一个认证入口），无需在插网线 / 连 Wi-Fi 之间手动切换配置。
如需强制指定，可传入环境变量：`BJUT_NETWORK_TYPE=wired autologin` 或 `BJUT_NETWORK_TYPE=wireless autologin`。

## macOS 禁止强制门户自动弹窗
macOS 默认在检测到校园网门户时弹出 `Captive Network Assistant`，弹窗关闭前会把网卡置于隔离态（导致 DNS/路由不可用、浏览器显示离线、`autologin` 失败）。
已通过系统配置全局关闭：
```bash
sudo defaults write /Library/Preferences/SystemConfiguration/com.apple.captive.control Active -boolean false
```
如需恢复（例如外出连酒店/机场 Wi-Fi 想恢复自动弹窗）：
```bash
sudo defaults delete /Library/Preferences/SystemConfiguration/com.apple.captive.control Active
```

## 额度查询与多账号管理（`bjut`）
```bash
bjut                    # 帮助
bjut quota              # 查询默认账号额度（含在线设备）
bjut quota S202500000   # 查询指定账号（也可用别名）
bjut devices            # 只看在线设备
bjut list               # 查看账号列表（★ 标记默认账号）
bjut add S202500000     # 添加账号，交互输入密码（也可 bjut add 账号 密码 别名）
bjut use S202500000     # 设为默认登录账号
bjut rm S202500000      # 删除账号
bjut info [账号]        # 查看账号详情
bjut whoami             # 当前默认账号
```

### 额度数据来源与算法
登录 `https://jfself.bjut.edu.cn`（Dr.COM 自助服务），抓取：
- `/Self/dashboard` —— 已用流量、可用流量、账户余额、套餐信息
- `/Self/service/consumeProtect` —— 本周期消费限额（999999 或 0 表示不限制）

```
真实可用额度 = 可用流量 + min(消费保护限额, 账户余额) / 单价
单价 = userGroup.flowRate = 0.001 元/MB（即 0.1 分/MB）
消费保护未设置时，透支上限就是账户余额
```

套餐总量取自 `userGroup.flowStart`（MB），如 122880 MB = 120 GB。

### 登录验证码
自助系统登录页要求 4 位数字验证码。实现方式：
- `captcha_ocr` —— Swift + macOS Vision 框架编译的本地 OCR（无外部依赖、无网络请求）
- 源码 `captcha_ocr.swift`，重新编译：`swiftc -O captcha_ocr.swift -o captcha_ocr`
- 识别错误会自动重试，最多 5 次

### 在线设备与多端登录上限
数据来自 `GET /Self/dashboard/getOnlineList`（JSON 数组）。每项含上线时间、
`useTime`（秒）、下行/上行字节数、IP、MAC、终端类型。

- 上限来自 `userGroup.ipMaxCount`（当前账号为 **3**，即最多 3 台设备同时在线）。
- 达到上限时 `quota` 与 `devices` 都会提示「⚠ 已达上限，新设备将无法登录」。
- 本机 IP（通过连接网关探测）会标记 `⟵ 这台`。
- 注意：`/Self/service/getMacList`（我的设备）是**已绑定 MAC 列表**，返回空，与在线状态无关，不要用它统计在线数。

### 文件
- `bjut.py` —— 统一入口（子命令分发）
- `accounts.py` —— 多账号存储 `~/.config/bjut/accounts.json`
- `quota.py` —— 登录 + 额度抓取 + 终端渲染
- `captcha_ocr` / `captcha_ocr.swift` —— 验证码识别
- `~/bin/bjut` —— 快捷命令包装（自动清代理）

## 代理绕过（重要）
校园网门户是内网地址，认证请求必须直连，不能走本机/系统代理。已做三层保证：

1. `bjut_auto_login.py` 中 `self.session.trust_env = False` + `self.session.proxies = {}`
   —— 忽略 `HTTP_PROXY/HTTPS_PROXY/ALL_PROXY` 以及 macOS 系统代理。
2. `check_network_status()` 改用独立 session 直连探测，不再用模块级 `requests.get`。
3. `run.sh` 在调用前 `unset` 所有代理变量并 `NO_PROXY=*`，兜底防止环境注入。

验证方法（故意给一个死代理仍应成功）：
```bash
HTTP_PROXY=http://127.0.0.1:1 HTTPS_PROXY=http://127.0.0.1:1 \
  "$HOME/Library/Application Support/bjut-autologin/.venv/bin/python" - <<'PY'
from bjut_auto_login import BJUTAutoLogin
a = BJUTAutoLogin('x','y','wired')
print(a.check_network_status(), a.get_v46ip())
PY
```
