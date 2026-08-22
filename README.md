# SMS2Desktop

Mac / Windows 局域网短信接收服务。Android 手机使用 [SmsForwarder](https://github.com/pppscn/SmsForwarder) 通过 Webhook 把短信发送到电脑，并以通知卡片显示短信。

## 安装依赖

项目依赖写在 `requirements.txt`。当前服务只使用 Python 标准库，Tkinter
属于 Python/系统组件，不能通过 pip 可靠安装。

macOS：

```bash
./install.command
```

Windows：双击 `install.bat`。

安装器会检查 Python、pip 和 Tkinter；macOS 在有 Homebrew 时会尝试自动安装对应版本的 `python-tk`，Windows 则会尝试使用 `winget` 安装 Python 3。

## 启动

### macOS

只双击 `SMS2Desktop.app` 启动。应用没有主窗口或终端窗口，收到短信时显示通知卡片。

需要调试时，请在 Terminal 中进入本目录后执行 `./start.command`。

从 GitHub 下载后，macOS 首次运行可能要求确认来源；右键点击
`SMS2Desktop.app`，选择“打开”并确认即可。应用包已包含运行脚本和默认配置，
即使 macOS 使用 App Translocation 隔离运行，也不会依赖应用包外的项目文件。

修改 `sms2desktop.py`、`config.json` 或 `app_launcher.c` 后，提交前执行：

```bash
./build_app.command
```

该命令会同步应用包资源、生成 Intel/Apple Silicon 通用启动器并重新签名。

## 配置

编辑 `config.json`：

```json
{
  "host": "auto",
  "port": 8787
}
```

`auto` 会选择当前默认路由对应的局域网 IPv4。也可以直接指定：

```json
{
  "host": "192.168.1.25",
  "port": 8899
}
```

如果端口被占用，修改 `port` 后重新启动。也可以临时覆盖：

```bash
./start.command --port 8899
```

### Windows

第一次使用先双击 `install.bat`。它会检查 Python、pip 和 Tkinter；如果系统有 winget 且没有 Python，会尝试自动安装 Python 3。

如果自动安装不可用，请安装 Python 3（建议使用 python.org 安装包，并勾选 `Add Python to PATH`），再重新运行 `install.bat`。

直接双击 `SMS2Desktop.vbs` 启动，启动时不会显示命令行窗口。调试时可双击 `SMS2Desktop.cmd`，或在命令行中运行：

```bat
SMS2Desktop.cmd --port 8899
```

使用 `SMS2Desktop.cmd` 或 `start.bat` 启动时，命令行会显示实际监听的局域网 IP 和端口；短信仍以通知卡片显示，不会额外弹出启动状态卡片。`SMS2Desktop.vbs` 为隐藏启动，不显示命令行。

首次运行 Windows 防火墙询问时，允许 Python 在“专用网络”通信。Windows 版本会读取系统工作区，自动避开底部或右侧任务栏。

## SmsForwarder

在手机上创建 Webhook 发送通道：

- 请求方式：`POST`
- WebServer：`http://<Mac局域网IP>:<端口>/webhook`
- WebParams：留空
- Secret：留空

## 日志

macOS：

```text
~/Library/Logs/SMS2Desktop.log
```

Windows：

```text
%LOCALAPPDATA%\SMS2Desktop\SMS2Desktop.log
```

日志只记录服务状态和错误，不记录短信来源或正文。
