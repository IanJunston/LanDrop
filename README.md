# LanDrop · 局域网投放站

[中文](README.md) | [English](README.en.md)

**把一台 Windows 电脑的某个文件夹，变成整个局域网都能用的文件站。**

不用装客户端，不用过网盘，不用记 IP——电脑开着，同一个 WiFi 下的手机、平板、别人的笔记本就能直接读写这个文件夹。给了两条互相独立的通道：资源管理器地址栏直接进，或者浏览器打开就能传。

Turn one folder on a Windows PC into a file station for the whole LAN. No client to install, no cloud in the middle. Two independent channels: a native SMB share you can open straight from Explorer, and a zero-install web page that works on any phone browser.

- **两条通道互不依赖**：SMB 被网络封了还有网页，网页服务停了 SMB 照常
- **零第三方依赖**：服务端纯 Python 标准库，界面是单文件 HTML，没有构建步骤
- **权限默认收紧**：共享区只读，上传只能落进 `_inbox`，删除和清空只允许本机操作
- **控制台独立于服务**：网页服务挂了、共享关了，控制台照样能把它启回来

---

## 快速开始

需要 Python 3.8 以上，Windows 10 / 11。

### 方式一：完整配置（推荐）

```powershell
# 1. 用管理员身份打开 PowerShell，进到项目目录
cd <项目目录>

# 2. 建账号、开共享、放行防火墙、把网络改成「专用」
.\setup.ps1 -User lan -Password 你的密码
```

```bat
:: 3. 双击 launch.bat 打开控制台，点网页服务卡片上的「启动」
launch.bat
```

控制台里会显示两个可用地址：

```
http://127.0.0.1:8080     本机
http://<本机IP>:8080      同一 WiFi 的手机 / 别人电脑
```

资源管理器地址栏输入 `\\<计算机名>\LanDrop`，账号填 `<计算机名>\lan`，密码就是刚才设的那个。

### 方式二：只要网页，不碰 SMB

```bat
start.bat
```

浏览器打开 `http://127.0.0.1:8080` 就能用。不建账号、不开共享、不需要管理员权限。

---

## 两条通道怎么选

| | SMB 共享 | 网页 |
|---|---|---|
| 入口 | 资源管理器地址栏 / 映射盘 | 任意浏览器 |
| 手机怎么用 | 装个支持 SMB 的文件管理器 | 不用装，直接开 |
| 读 | 全目录可读可写 | 全目录只读 |
| 写 | 直接在共享区增删改 | 只能传进 `_inbox` |
| 依赖 | 445 端口、网络类型为「专用」 | 8080 端口 |
| 适合 | 自己的设备之间搬文件 | 临时给别人的手机传一份 |

两条通道读取的是**同一个目录**，网页上看到的文件，SMB 那边也在。

---

## 目录结构

```
LanDrop/
├─ app/
│  ├─ server.py           HTTP 服务：列表、下载、ZIP、上传、删除
│  └─ static/index.html   单文件界面，含拖拽上传和进度
├─ docs/使用说明.md        中文详细说明与故障排查
├─ LanDrop.pyw            控制台（tkinter，独立于服务）
├─ setup.ps1              首次配置：账号 / 共享 / 防火墙 / 网络类型
├─ start.bat              只跑网页服务
├─ launch.bat             打开控制台
├─ fix_firewall.bat       单独补 8080 入站规则
├─ config.example.json    配置示例，复制成 config.json 使用
├─ CHANGELOG.md
└─ LICENSE
```

运行时会额外产生：`config.json`（你的配置）、`shared\`（共享目录）、`*.log`。这些都不进仓库。

---

## 它做了什么

**HTTP 层**（`app/server.py`，单文件）

- 目录列表、文件下载，支持 HTTP Range（视频能拖进度条）
- 整个目录打包成 ZIP 流式下载，不在磁盘上落临时包
- PUT 流式上传，边收边写，大文件不占内存；重名自动加 `(n)`
- 所有路径都过 `resolve()` 做穿越防护，`../` 出不了共享目录

**界面层**（`app/static/index.html`，单文件）

- 无框架、无构建、无外链，一个文件就是整个前端
- 拖拽多选上传，带单文件进度和整体进度
- 手机端自适应，触屏可用

**SMB 层**（Windows 自带）

- 由 `setup.ps1` 建本地账号 + `New-SmbShare` + NTFS 授权，两层权限都给到
- 本机访问自己的共享时 Windows 不走账号验证，所以控制台会自动建一个 `Z:` 盘持久映射来放行

**控制台**（`LanDrop.pyw`，tkinter）

- 启停网页服务、开关 SMB 共享、改配置、改账号密码
- 状态探测走注册表和 `netstat`，一轮 50 毫秒，不冻界面
- 改账号会弹 UAC，跑完自动同步 Windows 凭据、`Z:` 盘映射和 `连共享.bat`

---

## 常见问题

**手机打得开网页，SMB 连不上？**
要么网络类型是「公用」，要么 445 被防火墙拦了。管理员跑一次 `setup.ps1` 两样都会调好。

**资源管理器提示「你没有权限访问」？**
账号要写全称 `<计算机名>\<账号>`。只写账号名，Windows 会先拿它去匹配本机用户，然后失败。

**网络邻居里看不到这台电脑？**
正常。SMB1 关闭后系统的浏览列表就废弃了（`net view` 会报错误 6118），直接用地址栏。

**控制台和服务是什么关系？**
没关系。控制台只是个能启停服务的独立程序，服务不在它也能起来。

更多排障见 [docs/使用说明.md](docs/使用说明.md)。

---

## 许可

[MIT](LICENSE) © 2026 Ian Junston
