# ntfy-router

一个轻量级、自托管的消息转发程序：订阅经过认证的 [ntfy](https://ntfy.sh/) Topic，根据消息内容将新消息转发到 Telegram 和 Pushbullet。

- **包含 URL 的消息**：Telegram 归档完整原文；Pushbullet 为每个 URL 单独发送一条链接推送。
- **纯文本消息**：仅通过 Pushbullet 发送 Note。
- **轻量**：一个 Python 常驻进程，仅依赖 `requests`，不需要数据库、消息队列、Docker 或额外的入站端口。
- **服务管理**：通过 systemd 在 Linux 上运行。

## 消息转发规则

| ntfy 收到的消息 | Telegram | Pushbullet |
|---|---|---|
| 纯文本 | 不发送 | 发送 Note |
| 一条 URL（可附带文字） | 发送完整原文 | 发送一条 Link |
| 多条 URL | 完整原文只发送一次 | 每条 URL 分别发送一条 Link |
| 空消息或非文本事件 | 忽略 | 忽略 |

发送到 Pushbullet 的 Link 标题取自 URL 以外的附带文字；如果没有附带文字，则使用 `Saved link`。

## 如何判断链接

程序对每条消息做一次简单判断：**只要能从消息里提取出至少一个有效 URL，就按「含链接」处理；否则按「纯文本」处理。** 判断完全基于文本，不访问链接指向的网页。

URL 的提取规则如下：

1. **只看 `http://` 和 `https://` 开头**，大小写不敏感（`HTTPS://` 也能识别）。`ftp://`、`mailto:`、裸域名（如 `example.com`）都不算。
2. **遇到空白或引号、反引号、尖括号就截止**，例如 `https://a.com"文字"` 只取到 `https://a.com`。
3. **去掉尾部的常见标点**，包括中英文的 `.` `,` `!` `?` `;` `:` `)` `]` `}` 以及 `，。！？；：）】》」』"'`，避免把句子末尾的句号、括号算进链接。
4. **必须是合法网址**：去掉标点后还要能解析出协议和域名，否则丢弃。
5. **去重并保持顺序**：同一条消息里重复的 URL 只保留第一次出现的，最多取 `MAX_URLS_PER_MESSAGE` 条（默认 5 条）。

几个例子：

| 消息内容 | 结果 |
|---|---|
| `看看这个 https://example.com/news` | 含链接，提取 `https://example.com/news` |
| `访问 https://example.com，然后 https://a.org 也看看` | 含链接，提取两条，正文里的逗号不会算进链接 |
| `这是纯文本，没有网址` | 纯文本 |
| `去 example.com 看看` | 纯文本（没有 `http://` 或 `https://`） |

需要注意这是**简单的字符串规则，不是完整的 HTML 或 Markdown 解析器**：

- Markdown 链接 `[标题](https://example.com)` 里，方括号内容会当作普通文字，只提取出 URL 本身。
- 链接里如果本身含有右括号、引号等字符，可能被提前截断。
- HTML 标签里的属性、需要解码的转义字符等不保证正确处理。

由于 Telegram 的链接预览依赖目标网页能被 Telegram 服务器访问，即使程序正确提取了链接，如果目标站点屏蔽抓取、需要登录或没有提供预览信息，Telegram 仍可能只显示纯文本链接而不显示卡片。

## 环境要求

- Linux，Python 3.9 或更高版本，并支持 `venv`。
- 可通过 HTTPS 访问的 ntfy 服务（推荐使用 HTTPS）。
- 一个专用 ntfy 账号，该账号对目标 Topic 只有只读权限。
- 一个有权限向目标频道发消息的 Telegram Bot。
- 一个 Pushbullet Access Token。

## 1. 准备凭证

先在第三方平台准备好下面三样东西。这一步不需要本机安装任何程序，安装前后做都可以。把拿到的值先记下来，安装后再填入配置文件。

### 1.1 在 ntfy 上创建专用账号

建议为本程序创建独立账号，并且只授予它目标 Topic 的只读权限。以下命令适用于常见的 ntfy 部署方式，请根据实际 Topic 名称调整：

```bash
sudo ntfy user add ntfy-router
sudo ntfy access ntfy-router my-share read-only
```

根据提示设置账号密码，并记下用户名、密码和 Topic 名称。不要将 ntfy 管理员账号用于本程序。

### 1.2 创建 Telegram Bot

1. 通过 [@BotFather](https://t.me/BotFather) 创建 Bot，记下 Bot Token。
2. 将 Bot 添加到用于归档消息的 Telegram 频道。
3. 授予 Bot 发布消息的权限。
4. 记下频道标识：公开频道可以使用 `@频道用户名`，私有频道通常需要数字 Chat ID。

### 1.3 获取 Pushbullet Access Token

在 Pushbullet 账户设置中创建 Access Token 并记下来。请像保护密码一样保护这个 Token。

如果只想把推送发到某一台设备，而不是账号下的所有设备，还需要拿到那台设备的 `iden`。获取方法见下方「[获取 Pushbullet 设备 iden](#获取-pushbullet-设备-iden)」。

## 2. 安装程序

先克隆仓库，然后在项目目录中运行安装脚本：

```bash
git clone https://github.com/chenyue404/ntfy-router.git
cd ntfy-router
sudo ./install.sh
```

安装脚本会创建专用系统用户 `ntfy-router`，将程序安装到 `/opt/ntfy-router`，创建 systemd 服务，并生成配置文件 `/etc/ntfy-router/router.env`（内容来自 `.env.example`）。安装脚本只会在配置文件不存在时创建它，因此再次运行安装脚本不会覆盖已有凭据。

## 3. 填写配置文件

安装完成后，编辑配置文件，把第 1 步记下的凭证填进去：

```bash
sudoedit /etc/ntfy-router/router.env
```

需要填写 ntfy 地址、Topic、账号密码、Telegram 配置和 Pushbullet Token。各配置项的含义见下方「配置项」表格。

## 4. 启动服务

```bash
sudo systemctl enable --now ntfy-router
sudo systemctl status ntfy-router
sudo journalctl -u ntfy-router -f
```

## 配置项

所有配置均通过环境变量设置，配置文件为 `/etc/ntfy-router/router.env`：

| 变量 | 默认值 | 说明 |
|---|---|---|
| `NTFY_URL` | 必填 | ntfy 服务基础地址，例如 `https://ntfy.example.com` |
| `NTFY_TOPIC` | 必填 | 要订阅的 Topic 名称 |
| `NTFY_USERNAME` | 必填 | 专用 ntfy 用户名 |
| `NTFY_PASSWORD` | 必填 | 专用 ntfy 密码 |
| `TELEGRAM_BOT_TOKEN` | 启用 Telegram 转发时必填 | Telegram Bot Token |
| `TELEGRAM_CHAT_ID` | 启用 Telegram 转发时必填 | 频道用户名或 Chat ID |
| `PUSHBULLET_ACCESS_TOKEN` | 启用 Pushbullet 转发时必填 | Pushbullet Access Token |
| `PUSHBULLET_DEVICE_IDEN` | 空 | 只推送到指定设备；留空则推送到账号下所有设备 |
| `ROUTE_LINKS_TO_TELEGRAM` | `true` | 是否将包含 URL 的完整消息归档到 Telegram |
| `ROUTE_LINKS_TO_PUSHBULLET` | `true` | 是否将提取出的每条 URL 作为 Pushbullet Link 发送 |
| `ROUTE_TEXT_TO_PUSHBULLET` | `true` | 是否将纯文本作为 Pushbullet Note 发送 |
| `MAX_URLS_PER_MESSAGE` | `5` | 单条消息最多提取的 URL 数量 |
| `RECONNECT_SECONDS` | `5` | ntfy 连接断开后的重连等待秒数 |
| `REQUEST_TIMEOUT_SECONDS` | `20` | 调用外部 API 的超时时间（秒） |
| `LOG_LEVEL` | `INFO` | Python 日志级别 |

将对应的 `ROUTE_*` 配置设为 `false` 可以关闭某个转发目标。修改配置后需要重启服务：

```bash
sudo systemctl restart ntfy-router
```

## 获取 Pushbullet 设备 iden

`iden` 是 Pushbullet 给每台设备分配的唯一标识。不配置 `PUSHBULLET_DEVICE_IDEN` 时，推送会广播到账号下的所有设备；配置后只发到指定设备。

用你的 Access Token 调用设备列表接口即可拿到 iden：

```bash
curl --header 'Access-Token: 你的_PUSHBULLET_ACCESS_TOKEN' https://api.pushbullet.com/v2/devices
```

返回结果是 JSON，每台设备包含 `iden`（标识）和 `nickname`（设备名称）等字段，例如：

```json
{
  "devices": [
    {
      "iden": "ujpah72o0sjAoRtnM0jc",
      "nickname": "My iPhone",
      "model": "iPhone 15",
      "active": true
    },
    {
      "iden": "ms7AWefecQhAy00fZcJ0Bq",
      "nickname": "Office PC",
      "model": "Chrome",
      "active": true
    }
  ]
}
```

对照 `nickname` 找到目标设备，把它的 `iden` 填到 `/etc/ntfy-router/router.env`：

```bash
PUSHBULLET_DEVICE_IDEN=ujpah72o0sjAoRtnM0jc
```

保存后重启服务生效：

```bash
sudo systemctl restart ntfy-router
```

如果填了错误的 iden，Pushbullet 接口会返回错误，程序会在日志中记录 `Pushbullet forwarding failed`。此时核对 iden 是否正确，或留空恢复为广播到所有设备。

## 投递机制与可靠性边界

本项目刻意不引入持久化队列或数据库，因此需要了解以下限制：

- 程序订阅 ntfy 实时 JSON 消息流时不会请求历史消息回放。程序离线期间发布的消息，在重新连接后不会补发。
- ntfy 连接发生网络错误或断开时，程序会自动重连；但断线期间的消息可能丢失，这是为了保持实现简单而接受的取舍。
- Telegram 和 Pushbullet 相互独立：向其中一个平台发送失败，不会阻止程序尝试向另一个平台发送。
- 外部平台发送失败时只记录日志，不会持久化排队，也不会自动重试。
- 如果外部 API 请求发生超时，可能无法判断平台是否已经接收消息。因此，不能完全排除因网络超时造成重复投递的情况。

如果你的需求包括离线补发、可靠重试或严格去重，那么当前这个轻量实现并不适合直接满足这些要求；可以在确实需要时再引入持久化队列。

## 安全注意事项

- 建议使用 HTTPS 连接 ntfy。通过普通 HTTP 传输 Basic Auth 凭据会有被网络窃听的风险。
- 为程序使用独立 ntfy 账号，并且只授予目标 Topic 的只读权限。
- `/etc/ntfy-router/router.env` 应由 root 拥有，权限设置为 `0600`。
- 不要将 `.env`、`router.env`、Bot Token、账号密码或 Pushbullet Token 提交到 Git 仓库。
- 拥有 Pushbullet Token 的人可以操作对应账户；拥有 Telegram Bot Token 的人可以控制对应 Bot。
- 包含 URL 的消息会将**完整原文**转发到 Telegram 频道。不要向被监听的 Topic 发送密码、密钥等敏感信息。
- 程序只转发 HTTP(S) 链接，不会检查目标网站是否可信或安全。

## 日常管理

```bash
# 实时查看日志
sudo journalctl -u ntfy-router -f

# 重启服务
sudo systemctl restart ntfy-router

# 停止服务
sudo systemctl stop ntfy-router

# 取消开机自启
sudo systemctl disable ntfy-router
```

## 更新

更新程序就是拉取新代码、重新运行安装脚本、重启服务三步。安装脚本**不会覆盖**已有的 `/etc/ntfy-router/router.env`，你的 Token、Topic、Chat ID 等配置会保留。

更新前建议先备份配置文件：

```bash
sudo cp /etc/ntfy-router/router.env /etc/ntfy-router/router.env.bak
```

**1. 拉取新代码**

```bash
cd 仓库路径          # 换成你 clone 本项目的目录
git pull
```

**2. 重新运行安装脚本**

```bash
sudo ./install.sh
```

它会把新的 `router.py` 和 `requirements.txt` 覆盖到 `/opt/ntfy-router`，更新虚拟环境中的依赖，并刷新 systemd 服务文件。

**3. 检查是否有新增配置项**

对照仓库里的 `.env.example`，看新版本是否引入了新的环境变量。若有，用 `sudoedit /etc/ntfy-router/router.env` 手动添加；不需要的项可以留空。

**4. 重启服务并确认运行状态**

```bash
sudo systemctl restart ntfy-router
sudo journalctl -u ntfy-router -f
```

日志出现 `Connected to NTFY stream` 即表示新版本正常运行。

**回滚**

如果更新后出现问题，可以切回旧版本再安装一次：

```bash
git log --oneline            # 找到更新前的版本号
git checkout 旧版本号
sudo ./install.sh
sudo systemctl restart ntfy-router
```

回滚只会替换程序文件，配置同样不受影响。确认稳定后可以用 `git checkout main` 回到最新版本。

## 迁移到另一台服务器

1. 在新服务器上克隆本仓库。
2. 执行 `sudo ./install.sh`。
3. 通过安全方式将旧服务器 `/etc/ntfy-router/router.env` 中的配置复制到新服务器对应位置。
4. 启动新服务器上的服务。
5. 停止旧服务器上的服务，避免两台服务器同时转发同一批实时消息。

程序没有需要迁移的数据库或应用状态。

## 许可证

本项目采用 MIT License，详见 [LICENSE](LICENSE)。
